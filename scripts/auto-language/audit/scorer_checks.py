"""Targeted probes of score.py for the bugs an auditor looks for first.

Unlike recount.py, this script imports score.py and benchmark.py, because it tests them.
Each probe prints ok or FAIL. Probes:
1. Position k reads the prefix of k characters, and first_space reads the prefix that ends with the space.
2. A tie at the cut: tied English scores at the cut all stay English, and a Chinese score equal to the cut stays English.
3. The early window of the two-step policy stops before the first space, and the letter count is k.
4. A stream without a space: first_space is the whole stream, and the early window excludes it.
5. Real cases: every category has one language; the hard-subset flag matches the parser.
6. Real cases: how many Chinese streams have no space, and the recall of the best variants without them.
7. results/summary.md: the order of the test table, which sorts by recall alone.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/scorer_checks.py
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import benchmark  # noqa: E402
import score  # noqa: E402

failures = []


def check(condition, label):
    print(("ok    " if condition else "FAIL  ") + label)
    if not condition:
        failures.append(label)


def case(case_id, language, stream, category=None):
    return {"id": case_id, "language": language, "category": category or f"{language}_x", "stream": stream,
            "first_segment": benchmark.first_segment(stream), "first_segment_parses_as_pinyin": False}


def padded(cases, values):
    """score.Half refuses an empty hard subset, so add one English stream whose first word
    parses and one zh_initials stream whose first segment does not, both with p = 0.1."""
    english = dict(case("pad_en", "en", "he is "), first_segment_parses_as_pinyin=True)
    chinese = case("pad_zh", "zh", "dh ", category="zh_initials")
    values = dict(values, pad_en=np.full(6, 0.1), pad_zh=np.full(3, 0.1))
    return cases + [english, chinese], values


def probe_positions():
    cases = [case("e0", "en", "abc defgh "), case("z0", "zh", "nihaoma ")]
    values = {c["id"]: np.array([k / 1000.0 for k in range(1, len(c["stream"]) + 1)]) for c in cases}
    half = score.Half(*padded(cases, values))
    check(half.scores["3"][0] == 0.003 and half.scores["3"][1] == 0.003, "position '3' reads the prefix of 3 characters")
    check(half.scores["first_space"][0] == 0.004 and half.scores["first_space"][1] == 0.008,
          "first_space reads the prefix that ends with the first space ('abc ' is k=4, 'nihaoma ' is k=8)")
    check(half.early_max[0] == 0.003 and half.early_max[1] == 0.007, "the early window ends one character before the first space")


def probe_ties():
    english = np.array([0.9] * 5 + [0.5] * 200 + [0.1] * 795)
    threshold = score.threshold_for(english, 0.01)
    check(int((english >= threshold).sum()) == 5, "tied English scores at the cut all stay English (5 of 1,000 switch, below the 10 allowed)")
    check(not (0.5 >= threshold), "a Chinese score equal to the tied cut value stays English")


def probe_policy():
    cases = [case(f"e{i}", "en", "hello there ") for i in range(400)] + [case(f"z{i}", "zh", "nihaoma ") for i in range(10)]
    values = {}
    for c in cases:
        v = np.full(len(c["stream"]), 0.1)
        if c["language"] == "zh":
            v[6] = 0.99  # k = 7, the last letter before the space at k = 8
        values[c["id"]] = v
    half = score.Half(*padded(cases, values))
    switched, early, letters = half.policy(0.5, 0.5)
    check(bool(early[409]) and letters[409] == 7.0, "an early switch at the last letter before the space counts 7 letters")


def probe_no_space():
    cases = [case("z0", "zh", "woxiangmai"), case("e0", "en", "hello ")]
    values = {"z0": np.array([0.1] * 9 + [0.9]), "e0": np.full(6, 0.1)}
    half = score.Half(*padded(cases, values))
    check(half.scores["first_space"][0] == 0.9 and half.early_max[0] == 0.1,
          "a stream without a space: first_space is its last prefix, and the early window excludes that prefix")


def probe_real_cases():
    for split in benchmark.SPLITS:
        cases = benchmark.load_cases(split)
        mixed = {c["category"] for c in cases if c["category"].split("_")[0] != c["language"]}
        check(not mixed, f"{split}: every category belongs to one language")
        wrong = [c["id"] for c in cases
                 if c["first_segment_parses_as_pinyin"] != benchmark.parses_as_pinyin(c["first_segment"], open_end=(" " not in c["stream"]))]
        check(not wrong, f"{split}: first_segment_parses_as_pinyin matches the parser ({len(wrong)} differ)")
        english_open = [c["id"] for c in cases if c["language"] == "en" and " " not in c["stream"]]
        check(not english_open, f"{split}: every English stream holds a space ({len(english_open)} do not)")


def probe_no_space_share():
    test = benchmark.load_cases("test")
    no_space = np.array([" " not in c["stream"] for c in test])
    zh = np.array([c["language"] == "zh" for c in test])
    print(f"      test Chinese streams without a space (scored at 40 letters): {int((no_space & zh).sum())} of {int(zh.sum())}; "
          f"English: {int((no_space & ~zh).sum())}")
    recount = json.loads((HERE / "recount_output.json").read_text(encoding="utf-8"))
    for method in ("rules_g_chinese_words", "lexicon_bayes", "char_ngram_n4_aug", "discriminative_gbdt_lex", "engine_native_mixed"):
        cut = recount[method]["cuts"]["first_space"]["1%"]
        values, _ = score.load_predictions(method, "test", test)
        p = np.array([values[c["id"]][benchmark.first_space_k(c["stream"]) - 1] for c in test])
        all_recall = float(np.mean(p[zh] > cut))
        kept = zh & ~no_space
        print(f"      {method:26s} test recall {100 * all_recall:5.2f}%, without the no-space streams {100 * float(np.mean(p[kept] > cut)):5.2f}%, "
              f"no-space streams switched {int(np.sum(p[zh & no_space] > cut))} of {int((zh & no_space).sum())}")


def probe_summary_order():
    rows = json.loads((benchmark.RESULTS_DIR / "summary.json").read_text(encoding="utf-8"))["test"]
    top = [(r["method"], round(100 * r["recall_first_space_at_1pct"], 1), round(100 * r["false_switch_first_space_at_1pct"], 2)) for r in rows[:6]]
    print(f"      test table order (method, recall %, English false switches %): {top}")
    over = [r["method"] for r in rows if r["false_switch_first_space_at_1pct"] > 0.0125]
    print(f"      methods whose test false-switch rate at the 1% cut is above 1.25%: {over}")


if __name__ == "__main__":
    probe_positions()
    probe_ties()
    probe_policy()
    probe_no_space()
    probe_real_cases()
    probe_no_space_share()
    probe_summary_order()
    print(f"\n{len(failures)} failed" if failures else "\nall probes passed")
