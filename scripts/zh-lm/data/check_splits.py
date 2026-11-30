"""Checks that no document is in two splits. Uses only the Python standard library.

Checks, each one fails the run:
1. Every document in docs.dev.jsonl, docs.test.jsonl, train.index.tsv and heldout.index.tsv has the
   split that zh_text.split_of gives for its source and hash group id.
2. No (source, document id) and no (source, hash group id) is in two splits. The hash group of an
   LCCC dialogue is its first message, so two dialogues on one Weibo post count as one group.
3. Every case of zh-context.dev.jsonl comes from a dev document, and every case of
   zh-context.test.jsonl from a test document.

Usage, from the worktree root (WSL or Windows):
    python3 scripts/zh-lm/data/check_splits.py [train index] [heldout index]
"""
import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))

import zh_text as zt

DATA = ROOT / "build" / "zh-lm" / "data"


def read_docs(split):
    with open(DATA / "work" / f"docs.{split}.jsonl", encoding="utf-8") as handle:
        for row in handle:
            document = json.loads(row)
            yield document["source"], document["doc_id"], document["group_id"], document["style"]


def read_index(path):
    with open(path, encoding="utf-8") as handle:
        next(handle)
        for row in handle:
            _, style, source, doc_id, group_id, _ = row.rstrip("\n").split("\t")
            yield source, doc_id, group_id, style


def main():
    train_index = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA / "train.index.tsv"
    heldout_index = Path(sys.argv[2]) if len(sys.argv) > 2 else DATA / "heldout.index.tsv"
    splits = {
        "dev": list(read_docs("dev")), "test": list(read_docs("test")),
        "train": list(read_index(train_index)), "heldout": list(read_index(heldout_index)),
    }
    failures = []
    owner_of_doc, owner_of_group = {}, {}
    for split, documents in splits.items():
        wrong = sum(1 for source, _, group_id, style in documents if zt.split_of(source, group_id, style) != split)
        if wrong:
            failures.append(f"{wrong} documents in {split} hash to another split")
        for source, doc_id, group_id, _ in documents:
            for owner, key in ((owner_of_doc, (source, doc_id)), (owner_of_group, (source, group_id))):
                if owner.setdefault(key, split) != split:
                    failures.append(f"{key} is in {owner[key]} and {split}")
        print(f"{split}: {len(documents)} documents, {dict(collections.Counter(d[0] for d in documents))}")
    for split in ("dev", "test"):
        known = {f"{source}:{doc_id}" for source, doc_id, _, _ in splits[split]}
        with open(HERE / "cases" / f"zh-context.{split}.jsonl", encoding="utf-8") as handle:
            sources = {json.loads(row)["source"] for row in handle}
        outside = sources - known
        if outside:
            failures.append(f"{len(outside)} {split} case sources are not {split} documents, e.g. {sorted(outside)[:3]}")
        print(f"{split} cases come from {len(sources)} documents")
    if failures:
        for failure in failures[:20]:
            print("FAIL:", failure)
        raise SystemExit(f"{len(failures)} failures")
    print("PASS: no document or hash group is in two splits, and every case comes from a document of its split")


if __name__ == "__main__":
    main()
