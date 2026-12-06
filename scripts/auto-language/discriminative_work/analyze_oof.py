"""Error analysis on saved out-of-fold dev numbers (oof/<tag>.pkl).

Prints, at the first-space threshold that lets 1% of dev English streams switch: the English
streams that switch, the Chinese streams that do not, by category, and early-switch examples.

Usage: python analyze_oof.py <tag> [<tag> ...]   (several tags: the mean logit of the tags)
"""
import collections
import sys

import numpy as np

import tune_common as common
import benchmark
import score
from detectors import discriminative as D


def logit(p):
    p = np.clip(p, 1e-300, 1 - 1e-16)
    return D.SCORE_TEMPERATURE * np.log(p / (1 - p))


def combined(tags):
    dumps = [common.load_dump(tag) for tag in tags]
    return {key: 1 / (1 + np.exp(-np.mean([logit(d[key]) for d in dumps], axis=0) / D.SCORE_TEMPERATURE)) for key in dumps[0]}


def main():
    tags = sys.argv[1:]
    cases = benchmark.load_cases("dev")
    predictions = combined(tags)
    result, thresholds = common.evaluate(cases, predictions)
    print(common.headline(result))
    threshold = thresholds["first_space"]["1%"]
    early = thresholds["policy"]["early"]
    rows = []
    for case in cases:
        values = predictions[case["id"]]
        k = benchmark.first_space_k(case["stream"])
        early_max = values[:k - 1].max() if k > 1 else -1
        rows.append((case, values[k - 1], early_max))
    english = sorted([r for r in rows if r[0]["language"] == "en"], key=lambda r: -r[1])
    print(f"\nfirst-space threshold at 1%: {threshold:.6f}; English streams at or above it: {sum(r[1] >= threshold for r in english)}")
    print("first segments of the English streams that switch:",
          collections.Counter(r[0]["first_segment"] for r in english if r[1] >= threshold).most_common())
    print("by category:", collections.Counter(r[0]["category"] for r in english if r[1] >= threshold))
    for case, p, _ in english[:25]:
        print(f"  {p:.4f} {case['category']:16s} {case['detail']:22s} {case['stream'][:40]!r}")
    chinese = [r for r in rows if r[0]["language"] == "zh"]
    missed = [r for r in chinese if r[1] < threshold]
    print(f"\nChinese streams that do not switch at the first space: {len(missed)} of {len(chinese)}")
    print("by category:", collections.Counter(r[0]["category"] for r in missed))
    print("by detail:", collections.Counter((r[0]["category"], r[0]["detail"]) for r in missed).most_common(12))
    for category in ("zh_initials", "zh_word_commit", "zh_clause_slip", "zh_clause"):
        examples = sorted([r for r in missed if r[0]["category"] == category], key=lambda r: r[1])[:14]
        print(f"  {category}: " + ", ".join(f"{r[0]['first_segment']!r}({r[0]['intended'][:6]},{r[1]:.3f})" for r in examples))
    print(f"\nearly threshold {early:.6f}; English streams that switch early:")
    for case, _, early_max in sorted([r for r in rows if r[0]["language"] == "en"], key=lambda r: -r[2])[:15]:
        print(f"  {early_max:.4f} {case['category']:16s} {case['stream'][:30]!r}")
    letters = collections.Counter()
    for case, _, early_max in chinese:
        if early_max >= early:
            values = predictions[case["id"]]
            k = int(np.argmax(values >= early)) + 1
            letters[case["category"]] += 1
    print("Chinese streams that switch early, by category:", dict(letters))


if __name__ == "__main__":
    main()
