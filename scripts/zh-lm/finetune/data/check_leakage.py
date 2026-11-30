"""Checks that the fine-tune training cases do not leak into the benchmark dev and test cases.

Rules, for every training file given:
1. No case has an intended text equal to the intended text of a dev or test case (zh-context and
   Tatoeba). The texts are compared as they are and after normalize() of
   scripts/typing-evaluation/score.py.
2. No case has a context of 7 or more characters equal to the context of a dev or test case.
3. No Tatoeba case comes from a sentence that gave a dev or test case.
4. No intended text is in both the training split and the validation split.
5. Every case id is unique across the training files.

The script prints the counts per rule and per file and exits with code 1 when any count is not 0.

Usage, from the worktree root:
    python -I -X utf8 scripts/zh-lm/finetune/data/check_leakage.py [TRAIN_FILE VALIDATION_FILE]
The default files are build/zh-lm/finetune/data/train_lists.jsonl and train_val_lists.jsonl.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
from score import normalize  # noqa: E402

BENCH_CASES = [
    ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.dev.jsonl",
    ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.test.jsonl",
    ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.dev.jsonl",
    ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.test.jsonl",
]
BENCH_LISTS = sorted((ROOT / "build" / "zh-lm" / "bench" / "lists").glob("*.jsonl"))
CONTEXT_LEAK_MINIMUM = 7
DEFAULT_FILES = [ROOT / "build" / "zh-lm" / "finetune" / "data" / "train_lists.jsonl",
                 ROOT / "build" / "zh-lm" / "finetune" / "data" / "train_val_lists.jsonl"]


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def main():
    files = [Path(argument) for argument in sys.argv[1:]] or DEFAULT_FILES
    if len(files) != 2:
        raise SystemExit("give two files: the training split and the validation split")
    texts, contexts, sentences = set(), set(), set()
    for path in BENCH_CASES + BENCH_LISTS:
        for case in read_jsonl(path):
            texts.add(case["intended"])
            texts.add(normalize("pinyin", case["intended"]))
            if len(case.get("context", "")) >= CONTEXT_LEAK_MINIMUM:
                contexts.add(case["context"])
            if case.get("source", "").startswith("tatoeba:"):
                sentences.add(case["source"])
    print(f"benchmark: {len(BENCH_CASES)} case files and {len(BENCH_LISTS)} list files, {len(texts)} intended texts "
          f"(as they are and normalized), {len(contexts)} contexts of {CONTEXT_LEAK_MINIMUM}+ characters, "
          f"{len(sentences)} Tatoeba sentences")
    failures = 0
    split_texts = []
    ids = set()
    for path in files:
        cases = read_jsonl(path)
        shared_text = sum(1 for c in cases if c["intended"] in texts or normalize("pinyin", c["intended"]) in texts)
        shared_context = sum(1 for c in cases if len(c.get("context", "")) >= CONTEXT_LEAK_MINIMUM and c["context"] in contexts)
        shared_sentence = sum(1 for c in cases if c.get("source", "") in sentences)
        repeated_ids = sum(1 for c in cases if c["id"] in ids)
        ids.update(c["id"] for c in cases)
        long_contexts = sum(1 for c in cases if len(c.get("context", "")) >= CONTEXT_LEAK_MINIMUM)
        print(f"{path.name}: {len(cases)} cases, {len({c['intended'] for c in cases})} intended texts, "
              f"{long_contexts} contexts of {CONTEXT_LEAK_MINIMUM}+ characters")
        print(f"  rule 1, intended text of a dev or test case: {shared_text}")
        print(f"  rule 2, context of a dev or test case: {shared_context}")
        print(f"  rule 3, Tatoeba sentence of a dev or test case: {shared_sentence}"
              + ("" if "source" in cases[0] else " (this file has no source field; the case file holds it)"))
        print(f"  rule 5, repeated case ids: {repeated_ids}")
        failures += shared_text + shared_context + shared_sentence + repeated_ids
        split_texts.append({normalize("pinyin", c["intended"]) for c in cases})
    both = len(split_texts[0] & split_texts[1])
    print(f"rule 4, intended texts in both {files[0].name} and {files[1].name}: {both}")
    failures += both
    if failures:
        print(f"FAILED: {failures} leaks")
        raise SystemExit(1)
    print("passed: 0 leaks")


if __name__ == "__main__":
    main()
