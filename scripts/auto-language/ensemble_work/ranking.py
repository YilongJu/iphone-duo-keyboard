"""Ranks every scored method on the test half by the two-step policy.

The two-step policy of score.py switches early when p reaches the 0.5% early threshold before the
first space, and else at the first space with the 1% threshold. Both thresholds come from dev.
The script reads results/*.json and the test meta files, and reads no prediction file.
A method with dev numbers only is left out and named at the end.

Order: test two-step Pinyin recall, highest first; ties go to the lower test English false-switch
rate. A method whose test English false-switch rate under the policy is above 1.5% (the 0.5% early
budget plus the 1% budget at the space) gets the flag "over budget". The in-sample control
char_ngram_n4_aug_insample gets the flag "control": its dev thresholds come from training data.

Writes ensemble_work/out/ranking_test.tsv and prints the same table.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/ranking.py
"""
import common

POLICY_BUDGET = 0.015
CONTROLS = {"char_ngram_n4_aug_insample": "control (in-sample dev thresholds)"}
BASELINES = {"always_english", "pinyin_parse"}


def main():
    rows, dev_only = [], []
    for name in common.all_result_names():
        result = common.load_result(name)
        if result.get("test") is None:
            dev_only.append(name)
            continue
        test, dev = result["test"], result["dev"]
        meta = common.load_meta(name, "test")
        first = test["positions"]["first_space"]["targets"]["1%"]
        flags = []
        if name in CONTROLS:
            flags.append(CONTROLS[name])
        if name in BASELINES:
            flags.append("baseline")
        if test["policy"]["english_false_switch"] > POLICY_BUDGET:
            flags.append("over budget")
        rows.append({
            "method": name,
            "test_policy_recall": test["policy"]["pinyin_recall"],
            "test_policy_false_switch": test["policy"]["english_false_switch"],
            "test_policy_early_false_switch": test["policy"]["english_early_false_switch"],
            "test_policy_pinyin_early": test["policy"]["pinyin_early_switch_rate"],
            "test_letters_median": test["policy"]["letters_median"],
            "test_letters_p90": test["policy"]["letters_p90"],
            "dev_policy_recall": dev["policy"]["pinyin_recall"],
            "dev_policy_false_switch": dev["policy"]["english_false_switch"],
            "test_first_space_recall_1pct": first["pinyin_recall"],
            "test_first_space_false_switch_1pct": first["english_false_switch"],
            "test_k3_recall_1pct": test["positions"]["3"]["targets"]["1%"]["pinyin_recall"],
            "size_bytes": meta["size_bytes"],
            "us_per_call": meta["us_per_call"],
            "us_per_call_median": meta.get("us_per_call_median"),
            "us_per_call_p99": meta.get("us_per_call_p99"),
            "written_by": meta.get("written_by"),
            "flags": "; ".join(flags),
        })
    rows.sort(key=lambda row: (-row["test_policy_recall"], row["test_policy_false_switch"]))
    header = ["rank"] + list(rows[0].keys())
    table = []
    print(f"{'rank':>4} {'method':30s} {'recall':>7} {'FS':>6} {'dev rec':>7} {'1st sp':>7} {'k=3':>6} {'letters':>7} {'bytes':>10} {'us/call':>9} {'p99 us':>9}  flags")
    for rank, row in enumerate(rows, start=1):
        table.append([rank] + [row[key] for key in rows[0].keys()])
        median = "-" if row["test_letters_median"] is None else f"{row['test_letters_median']:.0f}/{row['test_letters_p90']:.0f}"
        p99 = "-" if row["us_per_call_p99"] is None else f"{row['us_per_call_p99']:.0f}"
        print(f"{rank:4d} {row['method']:30s} {100 * row['test_policy_recall']:6.1f}% {100 * row['test_policy_false_switch']:5.2f}% "
              f"{100 * row['dev_policy_recall']:6.1f}% {100 * row['test_first_space_recall_1pct']:6.1f}% {100 * row['test_k3_recall_1pct']:5.1f}% "
              f"{median:>7} {row['size_bytes']:10,d} {row['us_per_call']:9.1f} {p99:>9}  {row['flags']}")
    if dev_only:
        print(f"\nleft out, no test numbers (dev only): {', '.join(dev_only)}")
    common.write_tsv(common.OUT_DIR / "ranking_test.tsv", header, table)
    print(f"\nwrote {common.OUT_DIR / 'ranking_test.tsv'}")


if __name__ == "__main__":
    main()
