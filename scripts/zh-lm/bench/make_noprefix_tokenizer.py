"""Writes a copy of a Hugging Face Llama-type SentencePiece tokenizer that adds no leading space marker.

The tokenizer of Mxode/SmolLM-Chinese-180M (the Yi vocabulary) has add_prefix_space=true: its
tokenizer.json normalizer first prepends "▁" (U+2581) to every text, then replaces each space with
"▁". So encode("你好") gives ["▁", "你好"]. The benchmark encodes the context and each candidate
SEPARATELY, and a candidate follows the context with no space, so the stock tokenizer would put a
"▁" token in front of every candidate. The copy drops the Prepend step and keeps everything else.

Changes, and nothing else:
    tokenizer.json          normalizer: the Sequence [Prepend "▁", Replace " " -> "▁"] becomes the
                            single Replace " " -> "▁". The script stops on any other normalizer.
    tokenizer_config.json   the key add_prefix_space is removed (with the key set, transformers
                            rebuilds the tokenizer from tokenizer.model and ignores tokenizer.json).
    special_tokens_map.json copied as it is.
tokenizer.model is not copied, so transformers can only load the changed tokenizer.json.

Usage (WSL, converter venv): make_noprefix_tokenizer.py SOURCE_DIR TARGET_DIR
"""
import json
import shutil
import sys
from pathlib import Path

MARK = "▁"


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: make_noprefix_tokenizer.py SOURCE_DIR TARGET_DIR")
    source, target = Path(sys.argv[1]), Path(sys.argv[2])
    target.mkdir(parents=True, exist_ok=True)

    tokenizer = json.loads((source / "tokenizer.json").read_text(encoding="utf-8"))
    expected = {"type": "Sequence", "normalizers": [
        {"type": "Prepend", "prepend": MARK},
        {"type": "Replace", "pattern": {"String": " "}, "content": MARK}]}
    if tokenizer["normalizer"] != expected:
        raise SystemExit(f"unexpected normalizer: {tokenizer['normalizer']!r}")
    if tokenizer["pre_tokenizer"] is not None:
        raise SystemExit(f"unexpected pre_tokenizer: {tokenizer['pre_tokenizer']!r}")
    tokenizer["normalizer"] = expected["normalizers"][1]
    (target / "tokenizer.json").write_text(json.dumps(tokenizer, ensure_ascii=False), encoding="utf-8")

    config = json.loads((source / "tokenizer_config.json").read_text(encoding="utf-8"))
    if config.get("add_prefix_space") is not True:
        raise SystemExit(f"add_prefix_space is {config.get('add_prefix_space')!r}, expected true")
    del config["add_prefix_space"]
    (target / "tokenizer_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=1), encoding="utf-8")

    shutil.copyfile(source / "special_tokens_map.json", target / "special_tokens_map.json")
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
