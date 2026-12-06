"""Leakage checks for the auto language benchmark.

The script reads cases/dev.jsonl and cases/test.jsonl, and the prediction files of the best
variant of each family. The script imports neither score.py nor benchmark.py. It reports:
1. Sources that feed both halves: Tatoeba ids, and the documents behind en_domain
   (a StackExchange post, a GitHub file, an arXiv paper).
2. Text in both halves: the same stream, the same intended sentence or clause.
3. First segments of test streams that also start a dev stream, per category.
4. For each best variant: the first-space rate at the dev 1% cut on test streams whose first
   segment also starts a dev stream of the same category, against the rest. A trained model
   that memorises dev strings gains on the first group.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/leakage.py
"""
import collections
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recount  # noqa: E402  (the audit's own reader, not score.py)

ROOT = Path(__file__).resolve().parents[1]


def main():
    dev = recount.read_cases("dev")
    test = recount.read_cases("test")

    print("1. Sources in both halves")
    for prefix in ("tatoeba", "stackexchange", "github", "arxiv"):
        d = {c["source"] for c in dev if c["source"].startswith(prefix + ":")}
        t = {c["source"] for c in test if c["source"].startswith(prefix + ":")}
        print(f"   {prefix:14s} dev {len(d):5d}  test {len(t):5d}  shared {len(d & t)}")
    # A GitHub source names a file; a StackExchange source names a post or a comment id.
    for prefix, cut in (("github", 2), ("stackexchange", 2), ("arxiv", 2)):
        d = {":".join(c["source"].split(":")[:cut]) for c in dev if c["source"].startswith(prefix + ":")}
        t = {":".join(c["source"].split(":")[:cut]) for c in test if c["source"].startswith(prefix + ":")}
        print(f"   {prefix} site or repository level: dev {sorted(d)[:6]} ... shared {len(d & t)} of {len(d | t)}")

    print("\n2. Text in both halves")
    for category in sorted({c["category"] for c in dev}):
        ds = {c["stream"] for c in dev if c["category"] == category}
        ts = [c["stream"] for c in test if c["category"] == category]
        di = {c["intended"].replace(" ", "") for c in dev if c["category"] == category}
        ti = [c["intended"].replace(" ", "") for c in test if c["category"] == category]
        print(f"   {category:16s} test streams also in dev: {sum(s in ds for s in ts):4d} of {len(ts)}; "
              f"test intended text also in dev (same category): {sum(s in di for s in ti):4d}")
    dev_zh = {c["intended"].replace(" ", "") for c in dev if c["language"] == "zh"}
    test_zh = [c for c in test if c["language"] == "zh"]
    shared = [c for c in test_zh if c["intended"].replace(" ", "") in dev_zh]
    print(f"   Chinese test streams whose clause (any category) is also a dev Chinese clause: {len(shared)} of {len(test_zh)}")
    print(f"     by category: {dict(collections.Counter(c['category'] for c in shared))}")
    print(f"     examples: {[c['intended'] for c in shared[:12]]}")
    dev_en = {c["intended"] for c in dev if c["language"] == "en"}
    test_en = [c for c in test if c["language"] == "en"]
    print(f"   English test streams whose sentence is also a dev sentence: {sum(c['intended'] in dev_en for c in test_en)} of {len(test_en)}")

    print("\n3. Test first segments that also start a dev stream")
    dev_first = collections.defaultdict(set)
    dev_first_language = collections.defaultdict(set)
    for c in dev:
        dev_first[c["category"]].add(c["first_segment"])
        dev_first_language[c["language"]].add(c["first_segment"])
    for category in sorted(dev_first):
        rows = [c for c in test if c["category"] == category]
        same_category = sum(c["first_segment"] in dev_first[category] for c in rows)
        same_language = sum(c["first_segment"] in dev_first_language[c["language"]] for c in rows)
        other = "en" if category.startswith("zh") else "zh"
        other_language = sum(c["first_segment"] in dev_first_language[other] for c in rows)
        print(f"   {category:16s} n {len(rows):5d}: in dev same category {100 * same_category / len(rows):5.1f}%, "
              f"same language {100 * same_language / len(rows):5.1f}%, other language {100 * other_language / len(rows):5.1f}%")

    print("\n4. First-space rate at the dev 1% cut, test streams split by: first segment also starts a dev stream of the same category")
    groups = ["zh_initials", "zh_clause_slip", "zh_word_commit", "en_tatoeba_slip", "en_domain"]
    seen = np.array([c["first_segment"] in dev_first[c["category"]] for c in test])
    category = np.array([c["category"] for c in test])
    header = "   " + " " * 26 + "  ".join(f"{g:>26s}" for g in groups)
    print(header)
    print("   " + " " * 26 + "  ".join(f"{'seen / unseen (n)':>26s}" for _ in groups))
    for method in recount.BEST:
        recount.dev_cases, recount.test_cases = dev, test
        mine = recount.recount(method)
        half = mine["_halves"][1]
        cut = mine["cuts"]["first_space"]["1%"]
        switched = half.at_first_space > cut
        cells = []
        for g in groups:
            a = switched[(category == g) & seen]
            b = switched[(category == g) & ~seen]
            cells.append(f"{100 * a.mean():5.1f}% / {100 * b.mean():5.1f}% ({a.size}/{b.size})")
        print(f"   {method:26s}" + "  ".join(f"{cell:>26s}" for cell in cells))


if __name__ == "__main__":
    main()
