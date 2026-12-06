"""Checks the benchmark helpers and the scorer on synthetic predictions.

The checks write only to a temporary folder. They cover:
- stream positions and the Pinyin parser;
- the dev threshold rule, and ROC AUC against a pairwise count;
- the two-step policy;
- the scorer's refusal of a bad prediction file;
- the split of the real cases.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/checks/check_harness.py
"""
import json
import random
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark  # noqa: E402
import score  # noqa: E402

failures = []


def check(condition: bool, label: str) -> None:
    print(("ok    " if condition else "FAIL  ") + label)
    if not condition:
        failures.append(label)


def positions():
    check(benchmark.first_space_k("wo xiang ") == 3, "first_space_k counts the space")
    check(benchmark.second_space_k("wo xiang ") == 9, "second_space_k counts the second space")
    check(benchmark.first_space_k("dianhua") == 7 and benchmark.second_space_k("dianhua") == 7, "no space: the whole stream")
    check(benchmark.second_space_k("dianhua ") == 8, "one space: second_space is the whole stream")
    check(benchmark.current_segment("i want ") == "want" and benchmark.current_segment("i wa") == "wa", "current_segment")


def parser():
    cases = [("dianhua", False, True), ("xi'an", False, True), ("chang'e", False, True), ("zh", False, False),
             ("zh", True, True), ("dh", True, False), ("don't", True, False), ("xi'", True, True), ("xi'", False, False),
             ("'a", True, False), ("i", True, False), ("lue", False, True), ("woxiangmaiyigeshouji", False, True),
             ("shoujiy", False, False), ("shoujiy", True, True)]
    for segment, open_end, expected in cases:
        check(benchmark.parses_as_pinyin(segment, open_end=open_end) == expected, f"parses_as_pinyin({segment!r}, open_end={open_end}) is {expected}")


def thresholds():
    english = np.arange(1000) / 1000.0
    threshold = score.threshold_for(english, 0.01)
    check(int((english >= threshold).sum()) == 10, "1% of 1000 English scores switch at the 1% threshold")
    tied = np.array([1.0] * 30 + [0.0] * 970)
    threshold = score.threshold_for(tied, 0.01)
    check(threshold > 1.0 and int((tied >= threshold).sum()) == 0, "30 tied English scores at 1.0 force a threshold above 1")
    threshold = score.threshold_for(tied, 0.05)
    check(int((tied >= threshold).sum()) == 30 and threshold <= 1.0, "a 5% target lets the 30 tied scores switch")


def auc():
    rng = random.Random(7)
    chinese = np.array([rng.choice([0.0, 0.25, 0.5, 0.75, 1.0]) for _ in range(300)])
    english = np.array([rng.choice([0.0, 0.25, 0.5]) for _ in range(400)])
    pairwise = sum((c > e) + 0.5 * (c == e) for c in chinese for e in english) / (chinese.size * english.size)
    check(abs(score.roc_auc(chinese, english) - pairwise) < 1e-12, "ROC AUC equals the pairwise count with ties")


def synthetic_cases():
    cases = []
    for number in range(400):
        cases.append({"id": f"en-{number}", "language": "en", "category": "en_x", "stream": "hello there ",
                      "first_segment": "hello", "first_segment_parses_as_pinyin": number < 40})
    for number in range(200):
        cases.append({"id": f"zh-{number}", "language": "zh", "category": "zh_clause_slip" if number % 2 else "zh_initials",
                      "stream": "nihaoma ", "first_segment": "nihaoma", "first_segment_parses_as_pinyin": number % 4 == 0})
    return cases


def scorer():
    cases = synthetic_cases()
    oracle = {case["id"]: np.full(len(case["stream"]), 1.0 if case["language"] == "zh" else 0.0) for case in cases}
    half = score.Half(cases, oracle)
    result = score.score_half(half, score.dev_thresholds(half))
    first = result["positions"]["first_space"]
    check(first["auc"] == 1.0 and first["targets"]["1%"]["pinyin_recall"] == 1.0 and first["targets"]["1%"]["english_false_switch"] == 0.0,
          "a perfect detector gets AUC 1, full recall and no false switches")
    check(result["policy"]["pinyin_early_switch_rate"] == 1.0 and result["policy"]["letters_median"] == 1.0,
          "a perfect detector switches early after one letter")

    inverted = {case_id: 1.0 - values for case_id, values in oracle.items()}
    result = score.score_half(score.Half(cases, inverted), score.dev_thresholds(score.Half(cases, inverted)))
    check(result["positions"]["first_space"]["auc"] == 0.0 and result["policy"]["pinyin_recall"] == 0.0, "an inverted detector gets AUC 0 and no recall")

    # Chinese p rises to 0.9 at k = 4; English stays at 0.1 except 2 streams that reach 0.95 at the space.
    late = {}
    for case in cases:
        values = np.full(len(case["stream"]), 0.1)
        if case["language"] == "zh":
            values[3:] = 0.9
        elif case["id"] in ("en-0", "en-1"):
            values[5] = 0.95
        late[case["id"]] = values
    half = score.Half(cases, late)
    thresholds = score.dev_thresholds(half)
    result = score.score_half(half, thresholds)
    check(result["policy"]["letters_median"] == 4.0 and result["policy"]["pinyin_recall"] == 1.0, "the policy switches Chinese streams at the 4th letter")
    check(result["policy"]["english_false_switch"] == 2 / 400, "the 2 English streams that peak at the space switch there")
    group = result["groups"]["en_first_segment_parses_as_pinyin"]
    check(group["n"] == 40 and group["language"] == "en", "the hard English subset holds the 40 flagged streams")


def bad_files():
    cases = synthetic_cases()[:3]
    good = [f"{case['id']}\t{k}\t0.5" for case in cases for k in range(1, len(case["stream"]) + 1)]
    variants = {
        "a duplicate line": good + [good[0]],
        "a missing line": good[1:],
        "p above 1": [good[0].rsplit("\t", 1)[0] + "\t1.5"] + good[1:],
        "an unknown id": good + ["nobody\t1\t0.5"],
        "k past the stream end": good + [f"{cases[0]['id']}\t99\t0.5"],
    }
    saved = benchmark.PREDICTIONS_DIR
    with tempfile.TemporaryDirectory() as folder:
        benchmark.PREDICTIONS_DIR = Path(folder)
        meta = {"name": "probe", "split": "dev", "size_bytes": 0, "us_per_call": 1.0, "calls": len(good)}
        (Path(folder) / "probe.dev.meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (Path(folder) / "probe.dev.tsv").write_text("\n".join(good) + "\n", encoding="utf-8")
        values, _ = score.load_predictions("probe", "dev", cases)
        check(len(values) == 3, "a complete prediction file loads")
        for label, lines in variants.items():
            (Path(folder) / "probe.dev.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")
            try:
                score.load_predictions("probe", "dev", cases)
                check(False, f"the scorer refuses {label}")
            except SystemExit:
                check(True, f"the scorer refuses {label}")
        (Path(folder) / "probe.dev.tsv").write_text("\n".join(good) + "\n", encoding="utf-8")
        (Path(folder) / "probe.dev.meta.json").write_text(json.dumps(dict(meta, calls=len(good) + 1)), encoding="utf-8")
        try:
            score.load_predictions("probe", "dev", cases)
            check(False, "the scorer refuses a call count that differs from the file")
        except SystemExit:
            check(True, "the scorer refuses a call count that differs from the file")
    benchmark.PREDICTIONS_DIR = saved


def real_cases():
    for split in benchmark.SPLITS:
        cases = benchmark.load_cases(split)
        streams_ok = all(set(case["stream"]) <= benchmark.STREAM_CHARACTERS and 1 <= len(case["stream"]) <= benchmark.STREAM_MAX_LENGTH
                         and not case["stream"].startswith(" ") and "  " not in case["stream"] for case in cases)
        check(streams_ok, f"{split}: every stream uses letters, apostrophe and single spaces, 40 characters at most")
        check(all(case["first_segment"] == benchmark.first_segment(case["stream"]) for case in cases), f"{split}: first_segment matches the stream")
        check(all(case["split"] == split for case in cases) and len({case["id"] for case in cases}) == len(cases), f"{split}: ids are unique")
    dev = {case["stream"] for case in benchmark.load_cases("dev") if case["category"] != "zh_initials"}
    test = {case["stream"] for case in benchmark.load_cases("test") if case["category"] != "zh_initials"}
    check(not dev & test, "no stream outside zh_initials is in both halves")
    dev_sources = {case["source"] for case in benchmark.load_cases("dev") if case["source"].startswith("tatoeba:")}
    test_sources = {case["source"] for case in benchmark.load_cases("test") if case["source"].startswith("tatoeba:")}
    check(not dev_sources & test_sources, "no Tatoeba sentence feeds both halves")
    check(all(int(source.split(":")[1]) % 2 == 0 for source in dev_sources), "every dev Tatoeba id is even")


if __name__ == "__main__":
    positions()
    parser()
    thresholds()
    auc()
    scorer()
    bad_files()
    real_cases()
    print(f"\n{len(failures)} failed" if failures else "\nall checks passed")
    sys.exit(1 if failures else 0)
