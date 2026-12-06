"""Paired bootstrap of out-of-fold dev numbers: Pinyin recall at the first space at the 1% target.

Each round draws dev streams with replacement (English and Chinese apart), sets the 1% threshold
on the drawn English streams as score.py does, and measures recall on the drawn Chinese streams.
The same draw serves every tag, so the differences between tags are paired.

Usage: python bootstrap.py <tag> [<tag> ...]   (a tag "a+b" means the mean logit of a and b)
"""
import sys

import numpy as np

import tune_common as common
import benchmark
import score
from analyze_oof import combined

ROUNDS = 1000


def first_space_scores(cases, predictions):
    return np.array([predictions[case["id"]][benchmark.first_space_k(case["stream"]) - 1] for case in cases])


def main():
    tags = sys.argv[1:]
    cases = benchmark.load_cases("dev")
    is_chinese = np.array([case["language"] == "zh" for case in cases])
    scores = {tag: first_space_scores(cases, combined(tag.split("+"))) for tag in tags}
    english_rows, chinese_rows = np.flatnonzero(~is_chinese), np.flatnonzero(is_chinese)
    rng = np.random.default_rng(5)
    recalls = {tag: [] for tag in tags}
    for _ in range(ROUNDS):
        english = rng.choice(english_rows, english_rows.size)
        chinese = rng.choice(chinese_rows, chinese_rows.size)
        for tag in tags:
            threshold = score.threshold_for(scores[tag][english], 0.01)
            recalls[tag].append(np.mean(scores[tag][chinese] >= threshold))
    first = tags[0]
    for tag in tags:
        values = np.array(recalls[tag])
        line = f"{tag:28s} recall {values.mean():.4f} [{np.percentile(values, 2.5):.4f}, {np.percentile(values, 97.5):.4f}]"
        if tag != first:
            difference = values - np.array(recalls[first])
            line += f"  minus {first}: {difference.mean():+.4f} [{np.percentile(difference, 2.5):+.4f}, {np.percentile(difference, 97.5):+.4f}]"
        print(line)


if __name__ == "__main__":
    main()
