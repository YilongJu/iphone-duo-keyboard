"""Prints the dev errors of one tuned configuration at the first-space 1% threshold, from the
out-of-fold log-ratios that tune.py saved in tuning/<config>.oof.npz.

Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/char_ngram_work/errors.py dev_n5 [--show 40]
"""
import argparse
import collections
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np

import benchmark


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config")
    parser.add_argument("--show", type=int, default=30)
    parser.add_argument("--target", type=float, default=0.01)
    arguments = parser.parse_args()
    ratios = np.load(HERE / "tuning" / f"{arguments.config}.oof.npz")
    cases = benchmark.load_cases("dev")
    rows = []
    for case in cases:
        k = benchmark.first_space_k(case["stream"])
        rows.append((float(ratios[case["id"]][k - 1]), case))
    english = sorted((row for row in rows if row[1]["language"] == "en"), key=lambda row: -row[0])
    allowed = int(np.floor(arguments.target * len(english) + 1e-9))
    threshold = english[allowed][0]
    print(f"{arguments.config}: first-space log-ratio threshold {threshold:.3f} (first {allowed} English streams switch)")
    switched = [row for row in english if row[0] > threshold]
    print(f"\nEnglish streams that switch ({len(switched)}), by category:", collections.Counter(row[1]["category"] for row in switched))
    for ratio, case in switched[:arguments.show]:
        print(f"  {ratio:7.2f}  {case['category']:16s} {case['detail'][:22]:22s} {case['stream']!r}")
    missed = sorted((row for row in rows if row[1]["language"] == "zh" and row[0] <= threshold), key=lambda row: row[0])
    print(f"\nChinese streams that stay English ({len(missed)}), by category:", collections.Counter(row[1]["category"] for row in missed))
    by_category = collections.defaultdict(list)
    for row in missed:
        by_category[row[1]["category"]].append(row)
    for category, items in by_category.items():
        print(f" {category}:")
        for ratio, case in items[:arguments.show // 2]:
            print(f"  {ratio:7.2f}  {case['detail'][:22]:22s} {case['stream']!r}  {case['intended'][:20]}")


if __name__ == "__main__":
    main()
