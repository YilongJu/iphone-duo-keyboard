"""Lists the dev failure examples of one lexicon_bayes method from its dev prediction file.

The script reads predictions/<name>.dev.tsv and cases/dev.jsonl, sets the 1% first-space threshold
and the two-step policy thresholds with the functions of score.py, and prints:
- the English first segments that switch at the first space, with their counts;
- the Chinese streams that stay in English at the first space, by category, with examples;
- the English prefixes that make the two-step policy switch early.
The script reads the dev half only.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/detectors/lexicon_bayes_examples.py lexicon_bayes
"""
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

import benchmark  # noqa: E402
import score  # noqa: E402


def main():
    if len(sys.argv) != 2 or not sys.argv[1].startswith("lexicon_bayes"):
        raise SystemExit("usage: lexicon_bayes_examples.py <lexicon_bayes method name>")
    name = sys.argv[1]
    cases = benchmark.load_cases("dev")
    predictions, _meta = score.load_predictions(name, "dev", cases)
    half = score.Half(cases, predictions)
    thresholds = score.dev_thresholds(half)
    threshold = thresholds["first_space"]["1%"]
    at_space = half.scores["first_space"]
    print(f"{name}: first-space threshold at 1% = {threshold!r}; policy early {thresholds['policy']['early']!r}")

    english_switch = collections.Counter()
    for case, p in zip(cases, at_space):
        if case["language"] == "en" and p >= threshold:
            english_switch[(case["first_segment"], case["category"], case["detail"])] += 1
    print(f"\nEnglish streams that switch at the first space: {sum(english_switch.values())}")
    for (segment, category, detail), count in english_switch.most_common(40):
        print(f"  {count:4d}  {segment!r:18s} {category} {detail}")

    order = np.argsort(-np.where(half.is_chinese, -np.inf, at_space))
    print("\nHighest English first-space scores below the threshold:")
    shown = collections.Counter()
    for index in order:
        case = cases[index]
        if case["language"] != "en" or at_space[index] >= threshold:
            continue
        key = case["first_segment"]
        shown[key] += 1
        if shown[key] == 1 and len(shown) <= 15:
            print(f"  p={at_space[index]:.4f}  {key!r}")

    missed = collections.defaultdict(list)
    for case, p in zip(cases, at_space):
        if case["language"] == "zh" and p < threshold:
            missed[case["category"]].append((p, case))
    print("\nChinese streams that stay in English at the first space (1%):")
    for category, items in sorted(missed.items()):
        total = sum(1 for case in cases if case["category"] == category)
        print(f"  {category}: {len(items)} of {total}")
        segments = collections.Counter(case["first_segment"] for _, case in items)
        print("    most common first segments: " + ", ".join(f"{segment!r} x{count}" for segment, count in segments.most_common(12)))
        for p, case in sorted(items, key=lambda item: item[0])[:6]:
            print(f"    p={p:.4f}  {case['stream']!r}  {case['detail']}  {case['intended']}")

    early = thresholds["policy"]["early"]
    print(f"\nEnglish streams that switch early in the two-step policy (early threshold {early:.4f}):")
    triggers = collections.Counter()
    for case, values, first in zip(cases, half.values, half.first_space):
        if case["language"] != "en" or first <= 1:
            continue
        hits = np.flatnonzero(values[:first - 1] >= early)
        if hits.size:
            triggers[case["stream"][:hits[0] + 1]] += 1
    for prefix, count in triggers.most_common(20):
        print(f"  {count:4d}  {prefix!r}")


if __name__ == "__main__":
    main()
