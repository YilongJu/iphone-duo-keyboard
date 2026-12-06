"""Scores auto language detectors from their prediction files.

For each method name given, the scorer reads predictions/<name>.<split>.tsv and its .meta.json.
The scorer checks that every prefix of every stream has exactly one number, and writes
results/<name>.json. The scorer then rebuilds results/summary.md and results/summary.json from
every results file.

Every threshold comes from the dev half. A threshold for an English false-switch target is the
lowest one at which at most that share of dev English streams has p >= threshold. The scorer
applies the same threshold to the test half.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split dev pinyin_parse
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split both pinyin_parse always_english
--split dev reads and prints the dev half only. --split both also reads the test half.
"""
import argparse
import json
import math

import numpy as np

import benchmark

POSITIONS = [str(k) for k in range(1, 11)] + ["first_space", "second_space"]
TARGETS = {"0.5%": 0.005, "1%": 0.01, "2%": 0.02}
EARLY_TARGET = "0.5%"
LATE_TARGET = "1%"
FIXED_THRESHOLD = 0.5
SUMMARY_K = "4"
HARD_SUBSETS = ("en_first_segment_parses_as_pinyin", "zh_slip_or_initials", "zh_first_segment_not_pinyin")


# ---- Reading ----

def load_meta(name: str, split: str, lines: int) -> dict:
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json"
    if not path.exists():
        raise SystemExit(f"{path} is missing")
    meta = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    if meta.get("name") != name:
        problems.append(f"name is {meta.get('name')!r}, expected {name!r}")
    if meta.get("split") != split:
        problems.append(f"split is {meta.get('split')!r}, expected {split!r}")
    size = meta.get("size_bytes")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        problems.append(f"size_bytes is {size!r}, expected a whole number of bytes")
    speed = meta.get("us_per_call")
    if not isinstance(speed, (int, float)) or isinstance(speed, bool) or not math.isfinite(speed) or speed < 0:
        problems.append(f"us_per_call is {speed!r}, expected microseconds per call")
    if meta.get("calls") != lines:
        problems.append(f"calls is {meta.get('calls')!r}, but the prediction file has {lines} lines")
    if problems:
        raise SystemExit(f"{path}: " + "; ".join(problems))
    return meta


def load_predictions(name: str, split: str, cases: list[dict]) -> tuple[dict[str, np.ndarray], dict]:
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.tsv"
    if not path.exists():
        raise SystemExit(f"{path} is missing; run the detector with --split {split} first")
    values = {case["id"]: np.full(len(case["stream"]), np.nan) for case in cases}
    lines = 0
    with path.open(encoding="utf-8") as rows:
        for number, row in enumerate(rows, start=1):
            fields = row.rstrip("\n").split("\t")
            if len(fields) != 3:
                raise SystemExit(f"{path}:{number}: expected id<TAB>k<TAB>p, got {row!r}")
            case_id, k_text, p_text = fields
            if case_id not in values:
                raise SystemExit(f"{path}:{number}: unknown id {case_id!r} (were the cases rebuilt?)")
            k = int(k_text)
            stream_values = values[case_id]
            if not 1 <= k <= len(stream_values):
                raise SystemExit(f"{path}:{number}: k={k} is outside 1 to {len(stream_values)} for {case_id}")
            if not np.isnan(stream_values[k - 1]):
                raise SystemExit(f"{path}:{number}: a second line for {case_id} k={k}")
            p = float(p_text)
            if not math.isfinite(p) or not 0.0 <= p <= 1.0:
                raise SystemExit(f"{path}:{number}: p={p_text!r} is not a number from 0 to 1")
            stream_values[k - 1] = p
            lines += 1
    for case_id, stream_values in values.items():
        missing = np.flatnonzero(np.isnan(stream_values))
        if missing.size:
            raise SystemExit(f"{path}: {case_id} has no line for k={missing[0] + 1} (and {missing.size - 1} more)")
    return values, load_meta(name, split, lines)


# ---- Measures ----

def average_ranks(values: np.ndarray) -> np.ndarray:
    order = np.argsort(values, kind="mergesort")
    ordered = values[order]
    starts = np.flatnonzero(np.concatenate(([True], ordered[1:] != ordered[:-1])))
    ends = np.concatenate((starts[1:], [len(values)]))
    ranks = np.empty(len(values))
    ranks[order] = np.repeat((starts + ends - 1) / 2.0 + 1.0, ends - starts)
    return ranks


def roc_auc(chinese: np.ndarray, english: np.ndarray) -> float | None:
    """The chance that a Chinese stream scores above an English stream, ties counting half."""
    if chinese.size == 0 or english.size == 0:
        return None
    ranks = average_ranks(np.concatenate((chinese, english)))
    return float((ranks[:chinese.size].sum() - chinese.size * (chinese.size + 1) / 2.0) / (chinese.size * english.size))


def threshold_for(english: np.ndarray, target: float) -> float:
    """The lowest threshold at which at most `target` of these English scores are >= it."""
    allowed = int(math.floor(target * english.size + 1e-9))
    if allowed >= english.size:
        raise SystemExit(f"target {target} allows every one of {english.size} English streams to switch")
    highest_first = np.sort(english)[::-1]
    return float(np.nextafter(highest_first[allowed], np.inf))


def share(values: np.ndarray, threshold: float) -> float | None:
    return float(np.mean(values >= threshold)) if values.size else None


# ---- Stream tables ----

class Half:
    """The scores of one half, by position, and the masks of the groups."""

    def __init__(self, cases: list[dict], predictions: dict[str, np.ndarray]):
        self.cases = cases
        self.values = [predictions[case["id"]] for case in cases]
        self.is_chinese = np.array([case["language"] == "zh" for case in cases])
        self.first_space = np.array([benchmark.first_space_k(case["stream"]) for case in cases])
        self.first_segment_length = np.array([len(case["first_segment"]) for case in cases])
        self.scores = {}
        for k in range(1, 11):
            self.scores[str(k)] = np.array([values[k - 1] if len(values) >= k else np.nan for values in self.values])
        self.scores["first_space"] = np.array([values[k - 1] for values, k in zip(self.values, self.first_space)])
        self.scores["second_space"] = np.array([values[benchmark.second_space_k(case["stream"]) - 1] for values, case in zip(self.values, cases)])
        # The early positions are the characters typed before the first space.
        self.early_max = np.array([values[:k - 1].max() if k > 1 else -np.inf for values, k in zip(self.values, self.first_space)])
        self.groups = {}
        for category in dict.fromkeys(case["category"] for case in cases):
            self.groups[category] = np.array([case["category"] == category for case in cases])
        self.groups["en_first_segment_parses_as_pinyin"] = np.array(
            [case["language"] == "en" and case["first_segment_parses_as_pinyin"] for case in cases])
        self.groups["zh_slip_or_initials"] = np.array([case["category"] in ("zh_clause_slip", "zh_initials") for case in cases])
        self.groups["zh_first_segment_not_pinyin"] = np.array(
            [case["language"] == "zh" and not case["first_segment_parses_as_pinyin"] for case in cases])
        for group, mask in self.groups.items():
            languages = set(self.is_chinese[mask])
            if len(languages) != 1:
                raise SystemExit(f"group {group} mixes languages or is empty")

    def included(self, position: str) -> np.ndarray:
        return ~np.isnan(self.scores[position])

    def policy(self, early_threshold: float, late_threshold: float):
        """Switch at the first early k with p >= early_threshold, else at the first space when
        p >= late_threshold. Returns switched, switched early, and letters typed before the switch."""
        switched_early = self.early_max >= early_threshold
        switched = switched_early | (self.scores["first_space"] >= late_threshold)
        letters = np.full(len(self.cases), np.nan)
        for index, values in enumerate(self.values):
            if switched_early[index]:
                letters[index] = int(np.argmax(values[:self.first_space[index] - 1] >= early_threshold)) + 1
            elif switched[index]:
                letters[index] = self.first_segment_length[index]
        return switched, switched_early, letters


def dev_thresholds(dev: Half) -> dict:
    thresholds = {}
    for position in POSITIONS:
        english = dev.scores[position][dev.included(position) & ~dev.is_chinese]
        thresholds[position] = {key: threshold_for(english, target) for key, target in TARGETS.items()}
    thresholds["policy"] = {
        "early": threshold_for(dev.early_max[~dev.is_chinese], TARGETS[EARLY_TARGET]),
        "first_space": thresholds["first_space"][LATE_TARGET],
    }
    return thresholds


def policy_numbers(half: Half, mask: np.ndarray, switched, switched_early, letters) -> dict:
    chinese = bool(half.is_chinese[mask][0])
    numbers = {"n": int(mask.sum()), "switch_rate": float(switched[mask].mean()), "early_switch_rate": float(switched_early[mask].mean())}
    if chinese:
        typed = letters[mask & switched]
        numbers["letters_median"] = float(np.median(typed)) if typed.size else None
        numbers["letters_p90"] = float(np.percentile(typed, 90)) if typed.size else None
    return numbers


def score_half(half: Half, thresholds: dict) -> dict:
    result = {"positions": {}, "groups": {}, "policy": {}}
    for position in POSITIONS:
        included = half.included(position)
        scores = half.scores[position]
        chinese, english = scores[included & half.is_chinese], scores[included & ~half.is_chinese]
        entry = {"n_en": int(english.size), "n_zh": int(chinese.size), "auc": roc_auc(chinese, english), "targets": {}}
        for key in TARGETS:
            threshold = thresholds[position][key]
            entry["targets"][key] = {"threshold": threshold, "pinyin_recall": share(chinese, threshold), "english_false_switch": share(english, threshold)}
        entry["fixed_0.5"] = {"pinyin_recall": share(chinese, FIXED_THRESHOLD), "english_false_switch": share(english, FIXED_THRESHOLD)}
        result["positions"][position] = entry

    switched, switched_early, letters = half.policy(thresholds["policy"]["early"], thresholds["policy"]["first_space"])
    zh, en = half.is_chinese, ~half.is_chinese
    typed = letters[zh & switched]
    result["policy"] = {
        "early_threshold": thresholds["policy"]["early"], "first_space_threshold": thresholds["policy"]["first_space"],
        "pinyin_recall": float(switched[zh].mean()), "english_false_switch": float(switched[en].mean()),
        "pinyin_early_switch_rate": float(switched_early[zh].mean()), "english_early_false_switch": float(switched_early[en].mean()),
        "letters_median": float(np.median(typed)) if typed.size else None,
        "letters_p90": float(np.percentile(typed, 90)) if typed.size else None,
    }

    for group, mask in half.groups.items():
        chinese_group = bool(half.is_chinese[mask][0])
        entry = {"language": "zh" if chinese_group else "en", "n": int(mask.sum()), "positions": {}}
        for position in POSITIONS:
            included = half.included(position)
            scores = half.scores[position]
            members = scores[included & mask]
            others = scores[included & (~half.is_chinese if chinese_group else half.is_chinese)]
            auc = roc_auc(members, others) if chinese_group else roc_auc(others, members)
            rates = {key: share(members, thresholds[position][key]) for key in TARGETS}
            entry["positions"][position] = {"n": int(members.size), "auc": auc, "rate": rates, "rate_fixed_0.5": share(members, FIXED_THRESHOLD)}
        entry["policy"] = policy_numbers(half, mask, switched, switched_early, letters)
        result["groups"][group] = entry
    return result


# ---- Printing ----

def percent(value) -> str:
    return "   -  " if value is None else f"{100 * value:5.1f}%"


def number(value, digits=3) -> str:
    return "  -  " if value is None else f"{value:.{digits}f}"


def print_half(name: str, split: str, meta: dict, result: dict) -> None:
    print(f"\n=== {name}, {split} half: ships {meta['size_bytes']:,} bytes, {meta['us_per_call']:.2f} us per call")
    print("position      n_en  n_zh   AUC   Pinyin recall at English false-switch target (false switches on this half)   at p>=0.5")
    print("                                  0.5%              1%                2%")
    for position in POSITIONS:
        entry = result["positions"][position]
        cells = "  ".join(f"{percent(entry['targets'][key]['pinyin_recall'])} ({percent(entry['targets'][key]['english_false_switch'])})" for key in TARGETS)
        fixed = entry["fixed_0.5"]
        print(f"{position:12s} {entry['n_en']:5d} {entry['n_zh']:5d}  {number(entry['auc'])}  {cells}   {percent(fixed['pinyin_recall'])} ({percent(fixed['english_false_switch'])})")
    policy = result["policy"]
    print(f"two-step policy: Pinyin recall {percent(policy['pinyin_recall'])}, English false switches {percent(policy['english_false_switch'])} "
          f"(early {percent(policy['english_early_false_switch'])}); Pinyin switched early {percent(policy['pinyin_early_switch_rate'])}; "
          f"letters before the switch: median {number(policy['letters_median'], 1)}, 90th percentile {number(policy['letters_p90'], 1)}")
    print("groups: AUC and rate at the first space (Pinyin recall for zh, English false switches for en), then the two-step policy")
    print("group                               n    AUC    at 0.5%  at 1%   at 2%   | policy rate  early   letters median/p90")
    for group, entry in result["groups"].items():
        at = entry["positions"]["first_space"]
        rates = "  ".join(percent(at["rate"][key]) for key in TARGETS)
        policy = entry["policy"]
        letters = f"{number(policy.get('letters_median'), 1)}/{number(policy.get('letters_p90'), 1)}" if entry["language"] == "zh" else ""
        print(f"{group:34s} {entry['n']:5d}  {number(at['auc'])}  {rates} | {percent(policy['switch_rate'])}     {percent(policy['early_switch_rate'])}  {letters}")


# ---- Summary ----

def summary_row(result: dict, split: str) -> dict:
    half = result[split]
    run = result["run"][split]
    first = half["positions"]["first_space"]
    early = half["positions"][SUMMARY_K]
    groups = half["groups"]
    return {
        "method": result["name"], "split": split, "size_bytes": run["size_bytes"], "us_per_call": run["us_per_call"],
        "auc_first_space": first["auc"],
        "recall_first_space_at_1pct": first["targets"]["1%"]["pinyin_recall"],
        "false_switch_first_space_at_1pct": first["targets"]["1%"]["english_false_switch"],
        "recall_first_space_at_p_0.5": first["fixed_0.5"]["pinyin_recall"],
        "false_switch_first_space_at_p_0.5": first["fixed_0.5"]["english_false_switch"],
        f"recall_k{SUMMARY_K}_at_1pct": early["targets"]["1%"]["pinyin_recall"],
        "policy_pinyin_recall": half["policy"]["pinyin_recall"],
        "policy_english_false_switch": half["policy"]["english_false_switch"],
        "policy_letters_median": half["policy"]["letters_median"],
        "policy_letters_p90": half["policy"]["letters_p90"],
        "hard_zh_slip_or_initials_recall_first_space_at_1pct": groups["zh_slip_or_initials"]["positions"]["first_space"]["rate"]["1%"],
        "hard_en_pinyin_like_false_switch_first_space_at_1pct": groups["en_first_segment_parses_as_pinyin"]["positions"]["first_space"]["rate"]["1%"],
    }


def summary_table(rows: list[dict]) -> list[str]:
    header = ("| method | ships (bytes) | us per call | AUC at first space | Pinyin recall at first space, 1% | English false switches at first space, 1% "
              "| at first space with p >= 0.5: Pinyin recall / English false switches "
              f"| Pinyin recall after {SUMMARY_K} characters, 1% | two-step Pinyin recall | two-step English false switches "
              "| letters before switch, median / 90th percentile | slips and initials recall at first space, 1% "
              "| English with Pinyin-like first word, false switches at first space, 1% |")
    lines = [header, "|" + "---|" * header.count(" | ") + "---|"]
    for row in rows:
        lines.append(
            f"| {row['method']} | {row['size_bytes']:,} | {row['us_per_call']:.2f} | {number(row['auc_first_space'])} "
            f"| {percent(row['recall_first_space_at_1pct']).strip()} | {percent(row['false_switch_first_space_at_1pct']).strip()} "
            f"| {percent(row['recall_first_space_at_p_0.5']).strip()} / {percent(row['false_switch_first_space_at_p_0.5']).strip()} "
            f"| {percent(row[f'recall_k{SUMMARY_K}_at_1pct']).strip()} | {percent(row['policy_pinyin_recall']).strip()} "
            f"| {percent(row['policy_english_false_switch']).strip()} "
            f"| {number(row['policy_letters_median'], 1).strip()} / {number(row['policy_letters_p90'], 1).strip()} "
            f"| {percent(row['hard_zh_slip_or_initials_recall_first_space_at_1pct']).strip()} "
            f"| {percent(row['hard_en_pinyin_like_false_switch_first_space_at_1pct']).strip()} |")
    return lines


def rebuild_summary() -> None:
    results = []
    for path in sorted(benchmark.RESULTS_DIR.glob("*.json")):
        if path.name == "summary.json":
            continue
        results.append(json.loads(path.read_text(encoding="utf-8")))
    rows = {split: [summary_row(result, split) for result in results if result.get(split) is not None] for split in benchmark.SPLITS}
    for split in benchmark.SPLITS:
        rows[split].sort(key=lambda row: -(row["recall_first_space_at_1pct"] or 0.0))
    (benchmark.RESULTS_DIR / "summary.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n")
    lines = [
        "# Auto language benchmark: summary",
        "",
        "score.py writes this file from every file in results/. Each threshold comes from the dev half.",
        "\"1%\" means the threshold at which 1% of dev English streams switch to Chinese.",
        "The two-step policy switches early when p reaches the 0.5% early threshold before the first space,",
        "else at the first space with the 1% threshold. Its letter counts cover the Pinyin streams that switch.",
        "Rows are sorted by Pinyin recall at the first space.",
        "",
    ]
    for split in benchmark.SPLITS:
        lines += [f"## {split.capitalize()} half", ""]
        lines += summary_table(rows[split]) if rows[split] else ["No method has numbers on this half yet."]
        lines.append("")
    (benchmark.RESULTS_DIR / "summary.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"\nrebuilt results/summary.md and results/summary.json from {len(results)} results files")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", required=True, choices=["dev", "both"], help="dev: tune on dev only; both: also read the test half")
    parser.add_argument("names", nargs="+", help="method names, as in predictions/<name>.<split>.tsv")
    arguments = parser.parse_args()

    dev_cases = benchmark.load_cases("dev")
    test_cases = benchmark.load_cases("test") if arguments.split == "both" else None
    benchmark.RESULTS_DIR.mkdir(exist_ok=True)
    for name in arguments.names:
        if name == "summary":
            raise SystemExit("a method may not be named 'summary'")
        dev_predictions, dev_meta = load_predictions(name, "dev", dev_cases)
        dev = Half(dev_cases, dev_predictions)
        thresholds = dev_thresholds(dev)
        result = {"name": name, "splits_scored": ["dev"], "run": {"dev": dev_meta}, "thresholds": thresholds,
                  "dev": score_half(dev, thresholds), "test": None}
        print_half(name, "dev", dev_meta, result["dev"])
        if test_cases is not None:
            test_predictions, test_meta = load_predictions(name, "test", test_cases)
            result["test"] = score_half(Half(test_cases, test_predictions), thresholds)
            result["run"]["test"] = test_meta
            result["splits_scored"].append("test")
            print_half(name, "test", test_meta, result["test"])
        path = benchmark.RESULTS_DIR / f"{name}.json"
        path.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote results/{path.name}")
    rebuild_summary()


if __name__ == "__main__":
    main()
