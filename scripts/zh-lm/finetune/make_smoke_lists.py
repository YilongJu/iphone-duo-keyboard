"""Writes the smoke-test lists of train_zh.py: a 500-case slice of build/zh-lm/bench/lists/zh-context.dev.jsonl.

The slice is used ONLY to smoke-test the trainer and the export path. It never trains a real
model, and it never chooses a setting. The cases are ordered by the sha1 of their id, and the
first 500 are kept. Cases 1-400 go to smoke_train_lists.jsonl and cases 401-500 to
smoke_val_lists.jsonl, in build/zh-lm/finetune/smoke/.

Usage (any Python 3): python -I scripts/zh-lm/finetune/make_smoke_lists.py
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "build" / "zh-lm" / "bench" / "lists" / "zh-context.dev.jsonl"
OUT = ROOT / "build" / "zh-lm" / "finetune" / "smoke"
SLICE, TRAIN = 500, 400


def main():
    with open(SOURCE, encoding="utf-8") as file:
        cases = [json.loads(line) for line in file]
    cases.sort(key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())
    chosen = cases[:SLICE]
    OUT.mkdir(parents=True, exist_ok=True)
    for name, part in (("smoke_train_lists.jsonl", chosen[:TRAIN]), ("smoke_val_lists.jsonl", chosen[TRAIN:])):
        with open(OUT / name, "w", encoding="utf-8", newline="\n") as file:
            for case in part:
                file.write(json.dumps(case, ensure_ascii=False) + "\n")
        print(f"{OUT / name}: {len(part)} cases, {sum(case['intended_rank'] >= 0 for case in part)} with the intended reading in the list")


if __name__ == "__main__":
    main()
