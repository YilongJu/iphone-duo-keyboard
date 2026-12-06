"""Compares the best variants on test at one shared English false-switch rate. Diagnostic only.

The headline numbers use each method's dev 1% cut, and the methods then land at different test
false-switch rates (1.13% to 1.22%). A higher rate buys recall. This script sets the cut on the
test English streams themselves, at 1% for every method, so every method spends the same budget.
A cut set on test is no headline number. The script uses it only to check that the ranking holds
at an equal rate. A paired bootstrap resamples English and Chinese test streams together.

The script also prints the dev and test recall of every char_ngram variant, because that family
names a variant with lower dev recall as its best.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/matched_rate.py
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recount  # noqa: E402

METHODS = ["lexicon_bayes", "char_ngram_n4_aug", "char_ngram_n5_aug", "discriminative_gbdt_lex", "rules_g_chinese_words", "engine_native_mixed"]


def recall_at_own_cut(zh, en, allowed):
    cut = np.sort(en)[::-1][allowed]
    return float(np.mean(zh > cut))


def main():
    recount.dev_cases, recount.test_cases = recount.read_cases("dev"), recount.read_cases("test")
    scores = {}
    for method in METHODS:
        test = recount.recount(method)["_halves"][1]
        scores[method] = (test.at_first_space[test.zh], test.at_first_space[~test.zh])
    n_zh, n_en = scores[METHODS[0]][0].size, scores[METHODS[0]][1].size
    allowed = n_en // 100
    print(f"test cut set at {allowed} of {n_en} English streams ({100 * allowed / n_en:.2f}%)")
    for method in METHODS:
        zh, en = scores[method]
        print(f"  {method:26s} recall {100 * recall_at_own_cut(zh, en, allowed):5.2f}%")
    rng = np.random.default_rng(20261207)
    draws = 1000
    zh_index = rng.integers(0, n_zh, size=(draws, n_zh))
    en_index = rng.integers(0, n_en, size=(draws, n_en))
    boot = {m: np.array([recall_at_own_cut(scores[m][0][zi], scores[m][1][ei], allowed) for zi, ei in zip(zh_index, en_index)])
            for m in METHODS}
    print("paired bootstrap, 1,000 draws, 95% interval of the recall difference at the shared test rate:")
    for i, a in enumerate(METHODS):
        for b in METHODS[i + 1:]:
            d = boot[a] - boot[b]
            print(f"  {a} - {b}: {100 * d.mean():+.2f} points [{100 * np.percentile(d, 2.5):+.2f}, {100 * np.percentile(d, 97.5):+.2f}]")
    stored = json.loads((recount.AUDIT / "recount_output.json").read_text(encoding="utf-8"))
    print("char_ngram variants, recall at the dev 1% cut (English false switches):")
    for method in sorted(m for m in stored if m.startswith("char_ngram")):
        dev, test = stored[method]["dev"], stored[method]["test"]
        print(f"  {method:28s} dev {100 * dev['recall_1%']:5.2f}% ({100 * dev['fs_1%']:.2f}%)  "
              f"test {100 * test['recall_1%']:5.2f}% ({100 * test['fs_1%']:.2f}%)")


if __name__ == "__main__":
    main()
