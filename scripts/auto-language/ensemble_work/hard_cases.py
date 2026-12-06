"""Hard subsets: the numbers of the top methods per group, and real dev error examples.

Numbers come from results/<method>.json (score.py output), for both halves.
Error examples come from the dev prediction files only. An error is an outcome of the two-step
policy at the dev thresholds that score.py stored:
    English stream: the policy switches it (early, or at the first space).
    Chinese stream: the policy does not switch it.
The script also counts how the errors of the methods overlap per group, which bounds what a
combination of the methods can gain.

Writes ensemble_work/out/hard_cases<suffix>.tsv, hard_case_examples<suffix>.tsv and
hard_case_overlap<suffix>.tsv. The suffix is empty unless --suffix gives one.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/hard_cases.py [--suffix _x] [method ...]
With no method named, the script uses the three default methods below.
"""
import argparse
from collections import Counter

import numpy as np

import common

# The best variant of each of the three best families on test, as each family author chose it on dev.
DEFAULT_METHODS = ["char_ngram_n4_aug", "discriminative_gbdt_lex", "lexicon_bayes"]
EXAMPLES_PER_GROUP = 12


def policy_outcome(half, thresholds):
    switched, switched_early, letters = half.policy(thresholds["policy"]["early"], thresholds["policy"]["first_space"])
    return switched, switched_early


def describe(case, early: bool, early_k: int | None) -> str:
    stream = case["stream"]
    head = stream[: stream.find(" ") + 1] if " " in stream else stream
    tail = stream[len(head):][:28]
    text = f"'{head}'"
    if tail:
        text += f" + '{tail.rstrip()}...'"
    if case["language"] == "zh":
        text += f" = {case['intended']}"
    if early:
        text += f" (switched early at '{stream[:early_k]}')"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suffix", default="")
    parser.add_argument("methods", nargs="*")
    arguments = parser.parse_args()
    methods = arguments.methods or DEFAULT_METHODS
    suffix = arguments.suffix
    results = {name: common.load_result(name) for name in methods}
    cases, halves, _ = common.load_half("dev", methods)

    number_rows = []
    print("Per group: rate at the first space (1% threshold) and under the two-step policy, dev / test.")
    print("A Chinese group shows Pinyin recall; an English group shows English false switches.\n")
    for group, label in common.HARD_GROUPS:
        print(f"== {group}: {label}")
        for name in methods:
            result = results[name]
            dev_group, test_group = result["dev"]["groups"][group], result["test"]["groups"][group]
            row = [group, label, dev_group["language"], dev_group["n"], test_group["n"], name,
                   dev_group["positions"]["first_space"]["rate"]["1%"], test_group["positions"]["first_space"]["rate"]["1%"],
                   dev_group["policy"]["switch_rate"], test_group["policy"]["switch_rate"],
                   dev_group["policy"]["early_switch_rate"], test_group["policy"]["early_switch_rate"],
                   dev_group["positions"]["first_space"]["auc"], test_group["positions"]["first_space"]["auc"]]
            number_rows.append(row)
            print(f"   {name:26s} first space {100 * row[6]:5.1f}% / {100 * row[7]:5.1f}%   policy {100 * row[8]:5.1f}% / {100 * row[9]:5.1f}%"
                  f"   early {100 * row[10]:5.1f}% / {100 * row[11]:5.1f}%   AUC {row[12]:.4f} / {row[13]:.4f}")
    common.write_tsv(common.OUT_DIR / f"hard_cases{suffix}.tsv",
                     ["group", "label", "language", "n_dev", "n_test", "method",
                      "dev_first_space_1pct", "test_first_space_1pct", "dev_policy", "test_policy",
                      "dev_policy_early", "test_policy_early", "dev_auc_first_space", "test_auc_first_space"], number_rows)

    errors = {}
    early_k = {}
    for name in methods:
        half = halves[name]
        thresholds = results[name]["thresholds"]
        switched, switched_early = policy_outcome(half, thresholds)
        wrong = np.where(half.is_chinese, ~switched, switched)
        errors[name] = (wrong, switched_early)
        ks = {}
        for index in np.flatnonzero(switched_early):
            values = half.values[index]
            ks[index] = int(np.argmax(values[: half.first_space[index] - 1] >= thresholds["policy"]["early"])) + 1
        early_k[name] = ks

    any_half = halves[methods[0]]
    example_rows, overlap_rows = [], []
    print("\nDev errors under the two-step policy (examples, most frequent first segments first):")
    for group, label in common.HARD_GROUPS:
        mask = any_half.groups[group]
        print(f"\n== {group}: {label} ({int(mask.sum())} dev streams)")
        wrong_count = np.zeros(len(cases), dtype=int)
        for name in methods:
            wrong_count += errors[name][0]
        in_group = mask
        overlap = [int(np.sum(in_group & (wrong_count == count))) for count in range(1, len(methods) + 1)]
        overlap_rows.append([group, int(mask.sum())] + [int(np.sum(in_group & errors[name][0])) for name in methods] + overlap)
        print(f"   errors per method: " + ", ".join(f"{name} {int(np.sum(in_group & errors[name][0]))}" for name in methods))
        counts_label = " / ".join(str(count) for count in range(1, len(methods) + 1))
        print(f"   streams wrong for exactly {counts_label} of the methods: " + " / ".join(str(value) for value in overlap))
        for name in methods:
            wrong, switched_early = errors[name]
            indexes = np.flatnonzero(in_group & wrong)
            heads = Counter(cases[index]["first_segment"] for index in indexes)
            order = sorted(indexes, key=lambda index: (-heads[cases[index]["first_segment"]], cases[index]["first_segment"], index))
            shown, seen = [], set()
            for index in order:
                head = cases[index]["first_segment"]
                if head in seen:
                    continue
                seen.add(head)
                text = describe(cases[index], bool(switched_early[index]), early_k[name].get(index))
                count = heads[head]
                shown.append(f"{text} x{count}" if count > 1 else text)
                others = [other for other in methods if other != name and errors[other][0][index]]
                example_rows.append([group, name, cases[index]["id"], cases[index]["category"], head, count,
                                     bool(switched_early[index]), cases[index]["stream"], cases[index]["intended"],
                                     ",".join(others)])
                if len(shown) >= EXAMPLES_PER_GROUP:
                    break
            print(f"   {name}: " + "; ".join(shown))
    common.write_tsv(common.OUT_DIR / f"hard_case_examples{suffix}.tsv",
                     ["group", "method", "id", "category", "first_segment", "streams_with_this_first_segment",
                      "switched_early", "stream", "intended", "also_wrong_for"], example_rows)
    common.write_tsv(common.OUT_DIR / f"hard_case_overlap{suffix}.tsv",
                     ["group", "n_dev"] + [f"errors_{name}" for name in methods]
                     + [f"wrong_for_{count}_methods" for count in range(1, len(methods) + 1)], overlap_rows)

    print("\nAll streams: overlap of policy errors on dev")
    for language, chinese in (("English", False), ("Chinese", True)):
        mask = any_half.is_chinese == chinese
        wrong_count = sum(errors[name][0].astype(int) for name in methods)
        print(f"   {language}: per method " + ", ".join(f"{name} {int(np.sum(mask & errors[name][0]))}" for name in methods)
              + "; wrong for exactly " + " / ".join(str(count) for count in range(1, len(methods) + 1)) + ": " + " / ".join(str(int(np.sum(mask & (wrong_count == count)))) for count in range(1, len(methods) + 1)))
    print(f"\nwrote {common.OUT_DIR / f'hard_cases{suffix}.tsv'}, hard_case_examples{suffix}.tsv, hard_case_overlap{suffix}.tsv")


if __name__ == "__main__":
    main()
