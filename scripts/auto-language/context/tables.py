"""Prints the context study's results as Markdown tables.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/tables.py scripts/auto-language/context/results.json
"""
import json
import sys


def pct(value, digits=1) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def chain_table(method: str, entry: dict, splits: list[str], s_key: str, keys: list[str]) -> None:
    print(f"\n#### {method}, s = {s_key}\n")
    head = ["prior", "previous language", "b", "half", "English false switches", "same, Pinyin-like first word",
            "Pinyin recall", "zh_initials", "zh_word_commit", "wrong after a switch", "clear cases wrong",
            "wrong after a wrong", "wrong after a right", "chains with 3 wrong in a row"]
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for key in keys:
        row = entry["chains"][s_key][key]
        prior, source = key.split("|")
        for split in splits:
            m = row[split]
            cells = [prior, "true" if source == "true" else "keyboard's own", f"{row['b']:.2f}", split,
                     pct(m["english_false_switch"], 2), pct(m["english_pinyin_like_false_switch"]), pct(m["pinyin_recall"]),
                     pct(m["pinyin_recall_zh_initials"]), pct(m["pinyin_recall_zh_word_commit"]), pct(m["error_after_switch"]),
                     f"{m['clear_errors']} of {round(m['clear_share'] * m['sentences']):,}",
                     pct(m["error_given_previous_wrong"]), pct(m["error_given_previous_right"], 2),
                     pct(m["chains_with_run_3_or_more"], 2)]
            print("| " + " | ".join(cells) + " |")


def main() -> None:
    results = json.load(open(sys.argv[1], encoding="utf-8"))
    which = sys.argv[2] if len(sys.argv) > 2 else "all"
    splits = results["settings"]["splits"]
    for method, entry in results["methods"].items():
        print(f"\n### {method}: Platt slope {entry['calibration']['slope']:.3f}, intercept {entry['calibration']['intercept']:.3f}")
        if "recommended_prior" in entry:
            print(f"recommended prior: {entry['recommended_prior']}")
        if which in ("all", "chains"):
            for s_key in entry["chains"]:
                keys = list(entry["chains"][s_key].keys())
                chain_table(method, entry, splits, s_key, keys)
        if which in ("all", "override") and entry.get("override"):
            print(f"\n#### {method}: overrides, per 100 sentences\n")
            print("| s | prior | scope | half | taps | taps for keyboard errors | taps for lock errors | wrong and not fixed |")
            print("|---|---|---|---|---|---|---|---|")
            for s_key, rows in entry["override"].items():
                for key, row in rows.items():
                    prior, scope = key.split("|")
                    for split in splits:
                        m = row[split]
                        print(f"| {s_key} | {prior} | {scope} | {split} | {m['taps_per_100']:.2f} | {m['auto_error_taps_per_100']:.2f} | "
                              f"{m['lock_error_taps_per_100']:.2f} | {m['wrong_and_not_fixed_per_100']:.0f} |")
        if which in ("all", "offer") and entry.get("offer"):
            print(f"\n#### {method}: second-space offer\n")
            print("| setting | half | English decided Chinese: caught / errors (with a second space) | Chinese decided English: caught / errors (with a second space) | all errors caught | wrong offers among right sentences with a second space |")
            print("|---|---|---|---|---|---|")
            for setting, row in entry["offer"].items():
                for split in splits:
                    m = row[split]
                    a, b = m["english_decided_as_chinese"], m["chinese_decided_as_english"]
                    print(f"| {setting} | {split} | {a['caught']} / {a['errors']} ({a['errors_with_second_space']}) | "
                          f"{b['caught']} / {b['errors']} ({b['errors_with_second_space']}) | {m['all_caught']} / {m['all_errors']} = {pct(m['all_caught_share'])} | "
                          f"{pct(m['wrong_offers_among_right_with_second_space'], 2)} |")


if __name__ == "__main__":
    main()
