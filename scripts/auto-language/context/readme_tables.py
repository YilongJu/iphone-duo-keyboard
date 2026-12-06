"""Prints the compact tables of context/README.md from context/results.json.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/readme_tables.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAIN_METHODS = ["char_ngram_n4_aug", "ensemble_top3"]
Q1_PRIORS = ["cold|true", "s0=0.20,cap=1|true", "s0=0.20,cap=2|true", "s0=0.10,cap=2|true", "s0=0.10,cap=3|true", "s0=0.05,cap=3|true"]
Q2_PRIORS = ["s0=0.20,cap=1", "s0=0.20,cap=2", "s0=0.10,cap=2", "s0=0.10,cap=3", "s0=0.05,cap=3"]


def pct(value, digits=1) -> str:
    return "-" if value is None else f"{100 * value:.{digits}f}%"


def pair(row, key, digits=1) -> str:
    return f"{pct(row['dev'][key], digits)} / {pct(row['test'][key], digits)}"


def label(key: str) -> str:
    prior = key.split("|")[0]
    return "cold (b = 0)" if prior == "cold" else prior.replace("s0=", "s0 = ").replace(",cap=", ", cap ")


def main() -> None:
    results = json.loads((HERE / "results.json").read_text(encoding="utf-8"))
    methods = results["methods"]

    print("## Q1: prior from the true previous language. Cells: dev / test.")
    for method in MAIN_METHODS:
        for s in ("0.05", "0.10"):
            print(f"\n{method}, s = {s}\n")
            print("| prior | b | English false switches | English, Pinyin-like first word | Pinyin recall | zh_initials | zh_word_commit | wrong right after a switch | all sentences wrong |")
            print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
            for key in Q1_PRIORS:
                row = methods[method]["chains"][s][key]
                print(f"| {label(key)} | {row['b']:.2f} | {pair(row, 'english_false_switch', 2)} | {pair(row, 'english_pinyin_like_false_switch')} | "
                      f"{pair(row, 'pinyin_recall')} | {pair(row, 'pinyin_recall_zh_initials')} | {pair(row, 'pinyin_recall_zh_word_commit')} | "
                      f"{pair(row, 'error_after_switch')} | {pair(row, 'error_rate', 2)} |")

    print("\n## Q1: all sentences wrong, every switch rate, dev / test")
    for method in methods:
        print(f"\n{method}\n")
        print("| prior | s = 0.02 | s = 0.05 | s = 0.10 | s = 0.20 |")
        print("|---|---:|---:|---:|---:|")
        for key in ["cold|true", "s0=0.20,cap=2|true", "s0=0.20,cap=2|own"]:
            cells = [pair(methods[method]["chains"][s][key], "error_rate", 2) for s in ("0.02", "0.05", "0.10", "0.20")]
            source = "true" if key.endswith("true") else "keyboard's own"
            print(f"| {label(key)}, {source} | " + " | ".join(cells) + " |")

    print("\n## Q1: clear cases (cold |log odds| > 4), wrong sentences, s = 0.05, dev / test")
    for method in MAIN_METHODS:
        for key in ["cold|true", "s0=0.20,cap=2|true", "s0=0.20,cap=2|own", "s0=0.05,cap=3|own"]:
            row = methods[method]["chains"]["0.05"][key]
            d, t = row["dev"], row["test"]
            print(f"{method} {key}: dev {d['clear_errors']} of {round(d['clear_share'] * d['sentences'])} ({pct(d['clear_error_rate'], 3)}), "
                  f"test {t['clear_errors']} of {round(t['clear_share'] * t['sentences'])} ({pct(t['clear_error_rate'], 3)})")

    print("\n## Q1: one threshold for every s (set on dev chains at s = 0.05), dev / test")
    for method in MAIN_METHODS:
        print(f"\n{method}\n")
        print("| prior | measure | s = 0.02 | s = 0.05 | s = 0.10 | s = 0.20 |")
        print("|---|---|---:|---:|---:|---:|")
        for key in ["cold|true", "s0=0.20,cap=2|own"]:
            row = methods[method]["one_threshold"][key]
            for measure, name in (("english_false_switch", "English false switches"), ("pinyin_recall", "Pinyin recall")):
                cells = [f"{pct(row[s]['dev'][measure], 2)} / {pct(row[s]['test'][measure], 2)}" for s in ("0.02", "0.05", "0.10", "0.20")]
                print(f"| {label(key)} | {name} | " + " | ".join(cells) + " |")

    print("\n## Q2: true vs own previous language, s = 0.05, dev / test")
    for method in MAIN_METHODS:
        print(f"\n{method}\n")
        print("| prior | b | previous language | Pinyin recall | wrong right after a switch | wrong after a wrong sentence | wrong after a right sentence | chains with 3 wrong in a row | longest wrong run (dev / test) |")
        print("|---|---:|---|---:|---:|---:|---:|---:|---:|")
        for prior in Q2_PRIORS:
            for source in ("true", "own"):
                row = methods[method]["chains"]["0.05"][f"{prior}|{source}"]
                print(f"| {label(prior)} | {row['b']:.2f} | {'true' if source == 'true' else 'keyboard own'} | {pair(row, 'pinyin_recall')} | {pair(row, 'error_after_switch')} | "
                      f"{pair(row, 'error_given_previous_wrong')} | {pair(row, 'error_given_previous_right', 2)} | {pair(row, 'chains_with_run_3_or_more', 2)} | "
                      f"{row['dev']['longest_error_run']} / {row['test']['longest_error_run']} |")

    print("\n## Q3: taps per 100 sentences, dev / test (wrong and not fixed is 0 in every row)")
    for method in MAIN_METHODS:
        print(f"\n{method}\n")
        print("| s | prior | scope | taps | taps for keyboard errors | taps for lock errors |")
        print("|---:|---|---|---:|---:|---:|")
        for s, rows in methods[method]["override"].items():
            for key, row in rows.items():
                prior, scope = key.split("|")
                d, t = row["dev"], row["test"]
                if d["wrong_and_not_fixed_per_100"] != 0 or t["wrong_and_not_fixed_per_100"] != 0:
                    raise SystemExit("unfixed wrong sentences in the override results")
                print(f"| {s} | {label(prior)} | {scope} | {d['taps_per_100']:.2f} / {t['taps_per_100']:.2f} | "
                      f"{d['auto_error_taps_per_100']:.2f} / {t['auto_error_taps_per_100']:.2f} | {d['lock_error_taps_per_100']:.2f} / {t['lock_error_taps_per_100']:.2f} |")

    print("\n## Q4: second-space offer, dev / test")
    for method in methods:
        print(f"\n{method}\n")
        print("| setting | English decided Chinese: caught of errors | Chinese decided English: caught of errors | of those, errors with a second space | all errors caught | wrong offers among right sentences with a second space |")
        print("|---|---|---|---|---|---|")
        for setting, row in methods[method]["offer"].items():
            cells = []
            for split in ("dev", "test"):
                m = row[split]
                a, b = m["english_decided_as_chinese"], m["chinese_decided_as_english"]
                cells.append((f"{a['caught']} of {a['errors']}", f"{b['caught']} of {b['errors']}", f"{b['errors_with_second_space']}",
                              pct(m["all_caught_share"]), pct(m["wrong_offers_among_right_with_second_space"], 2)))
            print(f"| {setting} | " + " | ".join(f"{cells[0][i]} / {cells[1][i]}" for i in range(5)) + " |")


if __name__ == "__main__":
    main()
