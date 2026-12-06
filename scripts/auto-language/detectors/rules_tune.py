"""Tunes the rule detectors of rules.py on the dev half only.

The script scores settings in memory with the functions of score.py, so the numbers match what
score.py --split dev prints for the same settings. The script never reads the test half.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/detectors/rules_tune.py \
        --variant RulesE --set words=28827 --grid guard_base=8,10,12
    --variant names a class of rules.py; --set changes one setting; --grid tries every value of
    one or more settings (all combinations). --halves also scores the even and the odd dev
    streams apart, as a check that a setting does not fit one half of dev only.
"""
import argparse
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402

import benchmark  # noqa: E402
import score  # noqa: E402
from detectors import rules  # noqa: E402


def parse_value(text: str):
    if text in ("True", "False"):
        return text == "True"
    try:
        return int(text)
    except ValueError:
        return float(text)


def predictions_for(detector, cases):
    values = {}
    for case in cases:
        stream = case["stream"]
        values[case["id"]] = np.array([detector.p_chinese(stream[:k]) for k in range(1, len(stream) + 1)])
    return values


def headline(cases, values) -> dict:
    half = score.Half(cases, values)
    thresholds = score.dev_thresholds(half)
    result = score.score_half(half, thresholds)
    first = result["positions"]["first_space"]
    groups = result["groups"]
    policy = result["policy"]
    return {
        "auc": first["auc"],
        "r0.5": first["targets"]["0.5%"]["pinyin_recall"],
        "r1": first["targets"]["1%"]["pinyin_recall"],
        "r2": first["targets"]["2%"]["pinyin_recall"],
        "k3": result["positions"]["3"]["targets"]["1%"]["pinyin_recall"],
        "k5": result["positions"]["5"]["targets"]["1%"]["pinyin_recall"],
        "pol_r": policy["pinyin_recall"], "pol_f": policy["english_false_switch"],
        "pol_early": policy["pinyin_early_switch_rate"], "pol_letters": policy["letters_median"],
        "clause": groups["zh_clause"]["positions"]["first_space"]["rate"]["1%"],
        "slip": groups["zh_clause_slip"]["positions"]["first_space"]["rate"]["1%"],
        "words": groups["zh_word_commit"]["positions"]["first_space"]["rate"]["1%"],
        "init": groups["zh_initials"]["positions"]["first_space"]["rate"]["1%"],
        "en_slip_f": groups["en_tatoeba_slip"]["positions"]["first_space"]["rate"]["1%"],
    }


def show_first_space(cases, values, top: int) -> None:
    """Prints the English first segments with the highest p at the first space, and the Chinese
    first segments just above and below the 1% threshold, with stream counts."""
    from collections import Counter
    english, chinese = [], []
    for case in cases:
        k = benchmark.first_space_k(case["stream"])
        entry = (float(values[case["id"]][k - 1]), case["stream"][:k], case["category"])
        (chinese if case["language"] == "zh" else english).append(entry)
    threshold = score.threshold_for(np.array([p for p, _, _ in english]), score.TARGETS["1%"])
    english.sort(reverse=True)
    print(f"1% threshold at the first space: {threshold!r}")
    print("English first segments by p, highest first (p, segment, category, streams):")
    counts = Counter((round(p, 12), segment, category) for p, segment, category in english)
    shown = 0
    for (p, segment, category), count in sorted(counts.items(), key=lambda item: -item[0][0]):
        print(f"  {p:.6f} {segment!r:24s} {category:16s} x{count}{'   <- below threshold' if p < threshold and shown >= 0 else ''}")
        shown += 1
        if shown >= top:
            break
    missed = Counter((round(p, 12), segment.split(' ')[0][:24], category) for p, segment, category in chinese if p < threshold)
    print(f"Chinese first segments below the threshold ({sum(missed.values())} streams), highest p first:")
    for (p, segment, category), count in sorted(missed.items(), key=lambda item: -item[0][0])[:top]:
        print(f"  {p:.6f} {segment!r:28s} {category:16s} x{count}")
    by_category = Counter(category for p, _, category in chinese if p < threshold)
    print("missed Chinese by category:", dict(by_category))
    false = Counter(category for p, _, category in english if p >= threshold)
    print("English switches by category:", dict(false))
    # The early switches of the two-step policy: the highest p before the first space.
    early_english = []
    for case in cases:
        k = benchmark.first_space_k(case["stream"])
        stream_values = values[case["id"]][:k - 1]
        if case["language"] == "en" and stream_values.size:
            peak = int(np.argmax(stream_values))
            early_english.append((float(stream_values[peak]), case["stream"][:peak + 1], case["category"]))
    early_threshold = score.threshold_for(np.array([p for p, _, _ in early_english] + [-np.inf] * sum(
        1 for case in cases if case["language"] == "en" and benchmark.first_space_k(case["stream"]) == 1)), score.TARGETS["0.5%"])
    early_english.sort(reverse=True)
    print(f"early threshold (0.5%): {early_threshold!r}; English prefixes at or above it:")
    for p, prefix, category in early_english:
        if p < early_threshold:
            break
        print(f"  {p:.6f} {prefix!r:24s} {category}")


def line(row: dict) -> str:
    def pct(value):
        return "  -  " if value is None else f"{100 * value:5.1f}"
    return (f"AUC {row['auc']:.3f} | first space recall at 0.5/1/2%: {pct(row['r0.5'])} {pct(row['r1'])} {pct(row['r2'])}"
            f" | k3 {pct(row['k3'])} k5 {pct(row['k5'])} | policy {pct(row['pol_r'])} (en {pct(row['pol_f'])}, early {pct(row['pol_early'])}, "
            f"letters {row['pol_letters']}) | clause {pct(row['clause'])} slip {pct(row['slip'])} words {pct(row['words'])} "
            f"initials {pct(row['init'])} | en slip false {pct(row['en_slip_f'])}")


def objective_of(row: dict, objective: str) -> float:
    if objective == "first_space":
        return (row["r0.5"] + row["r1"] + row["r2"]) / 3.0
    return row["pol_r"] if row["pol_f"] <= 0.015 else 0.0


def coordinate_search(cases, variant, fixed: dict, search: list[str], rounds: int, objective: str) -> None:
    """Tries each value of one setting with the others held, keeps the best, and moves to the next
    setting. Ties keep the current value."""
    choices = []
    for item in search:
        key, values = item.split("=", 1)
        choices.append((key, [parse_value(value) for value in values.split(",")]))
    current = dict(fixed)
    for key, values in choices:
        current.setdefault(key, rules.DEFAULTS[key] if key not in variant.SETTINGS else variant.SETTINGS[key])
    memo = {}

    def evaluate(settings: dict) -> dict:
        key = tuple(sorted(settings.items()))
        if key not in memo:
            detector = variant(settings)
            detector.fit(cases)
            memo[key] = headline(cases, predictions_for(detector, cases))
        return memo[key]

    best_row = evaluate(current)
    print(f"start {objective_of(best_row, objective):.4f} {line(best_row)}", flush=True)
    for round_number in range(1, rounds + 1):
        changed = False
        for key, values in choices:
            for value in values:
                if value == current[key]:
                    continue
                trial = {**current, key: value}
                row = evaluate(trial)
                if objective_of(row, objective) > objective_of(best_row, objective) + 1e-9:
                    current, best_row, changed = trial, row, True
                    print(f"round {round_number} {key}={value}: {objective_of(row, objective):.4f} {line(row)}", flush=True)
        if not changed:
            break
    print("best settings: " + " ".join(f"--set {key}={value}" for key, value in sorted(current.items())))
    print(f"best {objective_of(best_row, objective):.4f} {line(best_row)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--variant", required=True, help="a class of rules.py, e.g. RulesE")
    parser.add_argument("--set", action="append", default=[], help="key=value")
    parser.add_argument("--grid", action="append", default=[], help="key=v1,v2,...")
    parser.add_argument("--halves", action="store_true", help="also score the even and odd dev streams apart")
    parser.add_argument("--show", type=int, default=0, help="print this many top English and missed Chinese first segments")
    parser.add_argument("--search", action="append", default=[],
                        help="key=v1,v2,...: coordinate search over these settings, one key at a time, in order")
    parser.add_argument("--rounds", type=int, default=2, help="passes of the coordinate search")
    parser.add_argument("--objective", choices=["first_space", "policy"], default="first_space",
                        help="first_space: mean Pinyin recall at the first space over the three targets; "
                             "policy: two-step Pinyin recall")
    arguments = parser.parse_args()

    cases = benchmark.load_cases("dev")
    variant = getattr(rules, arguments.variant)
    fixed = {}
    for item in arguments.set:
        key, value = item.split("=", 1)
        fixed[key] = parse_value(value)
    if arguments.search:
        coordinate_search(cases, variant, fixed, arguments.search, arguments.rounds, arguments.objective)
        return
    grid_keys, grid_values = [], []
    for item in arguments.grid:
        key, values = item.split("=", 1)
        grid_keys.append(key)
        grid_values.append([parse_value(value) for value in values.split(",")])
    for combination in itertools.product(*grid_values) if grid_keys else [()]:
        overrides = {**fixed, **dict(zip(grid_keys, combination))}
        detector = variant(overrides)
        detector.fit(cases)
        values = predictions_for(detector, cases)
        label = " ".join(f"{key}={value}" for key, value in dict(zip(grid_keys, combination)).items()) or "settings as given"
        print(f"{label:40s} {line(headline(cases, values))}", flush=True)
        if arguments.show:
            show_first_space(cases, values, arguments.show)
        if arguments.halves:
            for parity in (0, 1):
                part = cases[parity::2]
                part_values = {case["id"]: values[case["id"]] for case in part}
                print(f"{'  dev streams ' + ('even' if parity == 0 else 'odd'):40s} {line(headline(part, part_values))}", flush=True)


if __name__ == "__main__":
    main()
