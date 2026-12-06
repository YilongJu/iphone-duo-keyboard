"""Paired bootstrap of dev numbers, by source, for several methods against one reference method.

Each round draws dev sources with replacement, English and Chinese sources apart, and keeps every
stream of each drawn source. A source can hold several streams (a clean clause and its slipped
copies share a Tatoeba id), so drawing sources keeps related streams together.
In each round the script sets the thresholds on the drawn English streams as score.py does, and
measures on the drawn streams:
    first-space Pinyin recall at the 1% target
    two-step policy Pinyin recall (early threshold at 0.5% on the highest p before the first space,
    first-space threshold at 1%) and its English false-switch rate
The same draw serves every method, so the differences against the reference are paired.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/bootstrap.py <reference> <method> [<method> ...]
"""
import sys
from collections import defaultdict

import numpy as np

import common
from common import score

ROUNDS = 2000
SEED = 20261205


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    names = sys.argv[1:]
    reference = names[0]
    cases, halves, _ = common.load_half("dev", names)
    is_chinese = halves[reference].is_chinese
    by_source = defaultdict(list)
    for index, case in enumerate(cases):
        by_source[(case["language"], case["source"])].append(index)
    english_sources = [np.array(rows) for (language, _), rows in by_source.items() if language == "en"]
    chinese_sources = [np.array(rows) for (language, _), rows in by_source.items() if language == "zh"]
    rng = np.random.default_rng(SEED)

    first = {name: halves[name].scores["first_space"] for name in names}
    early = {name: halves[name].early_max for name in names}
    measures = {name: {"first_space_recall": [], "policy_recall": [], "policy_false_switch": []} for name in names}
    for _ in range(ROUNDS):
        english = np.concatenate([english_sources[i] for i in rng.integers(0, len(english_sources), len(english_sources))])
        chinese = np.concatenate([chinese_sources[i] for i in rng.integers(0, len(chinese_sources), len(chinese_sources))])
        for name in names:
            late = score.threshold_for(first[name][english], 0.01)
            early_threshold = score.threshold_for(early[name][english], 0.005)
            measures[name]["first_space_recall"].append(np.mean(first[name][chinese] >= late))
            switched_zh = (early[name][chinese] >= early_threshold) | (first[name][chinese] >= late)
            switched_en = (early[name][english] >= early_threshold) | (first[name][english] >= late)
            measures[name]["policy_recall"].append(np.mean(switched_zh))
            measures[name]["policy_false_switch"].append(np.mean(switched_en))

    print(f"Paired bootstrap by source on dev, {ROUNDS} rounds, {len(english_sources)} English and {len(chinese_sources)} Chinese sources.")
    print(f"Reference: {reference}. Intervals are 2.5th to 97.5th percentiles.\n")
    rows = []
    for measure in ("policy_recall", "first_space_recall", "policy_false_switch"):
        print(f"== {measure}")
        base = np.array(measures[reference][measure])
        for name in names:
            values = np.array(measures[name][measure])
            low, high = np.percentile(values, [2.5, 97.5])
            line = f"   {name:28s} {100 * values.mean():6.2f}% [{100 * low:6.2f}, {100 * high:6.2f}]"
            row = [measure, name, values.mean(), low, high, "", "", ""]
            if name != reference:
                difference = values - base
                d_low, d_high = np.percentile(difference, [2.5, 97.5])
                line += f"   minus {reference}: {100 * difference.mean():+.2f} [{100 * d_low:+.2f}, {100 * d_high:+.2f}] points"
                row[5:] = [difference.mean(), d_low, d_high]
            print(line)
            rows.append(row)
    common.write_tsv(common.OUT_DIR / f"bootstrap_vs_{reference}.tsv",
                     ["measure", "method", "mean", "low_2.5", "high_97.5", "difference_mean", "difference_low_2.5", "difference_high_97.5"], rows)
    print(f"\nwrote {common.OUT_DIR / f'bootstrap_vs_{reference}.tsv'}")


if __name__ == "__main__":
    main()
