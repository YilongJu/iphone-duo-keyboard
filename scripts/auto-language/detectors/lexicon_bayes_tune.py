"""Tunes the lexicon_bayes family on the dev half only.

For each setting, the script fits a detector on dev, computes p only at the prefixes the scorer
reads (every k before the first space, k = 1 to 10, the first space and the second space), and
scores dev in memory with the functions of score.py. The script never reads the test half.

Each setting is a variant class of detectors/lexicon_bayes.py plus attribute overrides in JSON.
The script appends one line per setting to detectors/lexicon_bayes_tuning.tsv.

Usage, from the worktree root (at most 4 worker processes):
    PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/detectors/lexicon_bayes_tune.py \
        --workers 4 'LexiconBayes {"SLIP_RATE": 0.003}' 'LexiconBayes {"SLIP_RATE": 0.03}'
"""
import argparse
import json
import math
import multiprocessing
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np  # noqa: E402

import benchmark  # noqa: E402
import score  # noqa: E402

LOG = HERE / "lexicon_bayes_tuning.tsv"
COLUMNS = ["setting", "auc_fs", "recall_fs_05", "recall_fs_1", "recall_fs_2", "fs_fs_1", "recall_k3_1", "recall_k5_1", "policy_recall", "policy_fs",
           "policy_letters_median", "fixed_recall_fs", "fixed_fs_fs", "clause", "slip", "word", "initials",
           "en_pinyin_like_fs", "minutes"]


def needed_ks(stream: str) -> list[int]:
    first = benchmark.first_space_k(stream)
    second = benchmark.second_space_k(stream)
    ks = set(range(1, min(10, len(stream)) + 1)) | set(range(1, first + 1)) | {second}
    return sorted(ks)


def evaluate(spec: str) -> dict:
    from detectors import lexicon_bayes

    class_name, _, overrides_text = spec.partition(" ")
    overrides = json.loads(overrides_text) if overrides_text.strip() else {}
    detector_class = getattr(lexicon_bayes, class_name)
    detector = detector_class()
    for key, value in overrides.items():
        if not hasattr(detector_class, key):
            raise SystemExit(f"{class_name} has no setting {key}")
        setattr(detector, key, value)
    start = time.perf_counter()
    cases = benchmark.load_cases("dev")
    detector.fit(cases)
    predictions = {}
    for case in cases:
        stream = case["stream"]
        values = np.full(len(stream), np.nan)
        for k in needed_ks(stream):
            values[k - 1] = detector.p_chinese(stream[:k])
        predictions[case["id"]] = values
    half = score.Half(cases, predictions)
    thresholds = score.dev_thresholds(half)
    result = score.score_half(half, thresholds)
    positions, groups, policy = result["positions"], result["groups"], result["policy"]
    fs = positions["first_space"]
    row = {
        "setting": spec,
        "auc_fs": fs["auc"],
        "recall_fs_05": fs["targets"]["0.5%"]["pinyin_recall"],
        "recall_fs_1": fs["targets"]["1%"]["pinyin_recall"],
        "recall_fs_2": fs["targets"]["2%"]["pinyin_recall"],
        "fs_fs_1": fs["targets"]["1%"]["english_false_switch"],
        "recall_k3_1": positions["3"]["targets"]["1%"]["pinyin_recall"],
        "recall_k5_1": positions["5"]["targets"]["1%"]["pinyin_recall"],
        "policy_recall": policy["pinyin_recall"],
        "policy_fs": policy["english_false_switch"],
        "policy_letters_median": policy["letters_median"],
        "fixed_recall_fs": fs["fixed_0.5"]["pinyin_recall"],
        "fixed_fs_fs": fs["fixed_0.5"]["english_false_switch"],
        "clause": groups["zh_clause"]["positions"]["first_space"]["rate"]["1%"],
        "slip": groups["zh_clause_slip"]["positions"]["first_space"]["rate"]["1%"],
        "word": groups["zh_word_commit"]["positions"]["first_space"]["rate"]["1%"],
        "initials": groups["zh_initials"]["positions"]["first_space"]["rate"]["1%"],
        "en_pinyin_like_fs": groups["en_first_segment_parses_as_pinyin"]["positions"]["first_space"]["rate"]["1%"],
        "minutes": (time.perf_counter() - start) / 60.0,
    }
    return row


def formatted(value) -> str:
    if isinstance(value, float):
        return f"{value:.4f}"
    return "" if value is None else str(value)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("settings", nargs="+", help="'ClassName {json overrides}'")
    parser.add_argument("--workers", type=int, default=1)
    arguments = parser.parse_args()
    if not 1 <= arguments.workers <= 4:
        raise SystemExit("use 1 to 4 workers")
    if arguments.workers == 1:
        rows = [evaluate(spec) for spec in arguments.settings]
    else:
        with multiprocessing.get_context("spawn").Pool(min(arguments.workers, len(arguments.settings))) as pool:
            rows = pool.map(evaluate, arguments.settings, chunksize=1)
    new_file = not LOG.exists()
    with LOG.open("a", encoding="utf-8", newline="\n") as log:
        if new_file:
            log.write("\t".join(COLUMNS) + "\n")
        for row in rows:
            log.write("\t".join(formatted(row[column]) for column in COLUMNS) + "\n")
    for row in rows:
        print(f"{row['setting']}\n  AUC {row['auc_fs']:.3f}  recall@1% first space {100 * row['recall_fs_1']:.1f}% (FS {100 * row['fs_fs_1']:.2f}%)"
              f"  at 0.5% {100 * row['recall_fs_05']:.1f}%  at 2% {100 * row['recall_fs_2']:.1f}%  k3 {100 * row['recall_k3_1']:.1f}%  k5 {100 * row['recall_k5_1']:.1f}%  policy {100 * row['policy_recall']:.1f}% / {100 * row['policy_fs']:.2f}%"
              f" letters {row['policy_letters_median']}  p>=0.5 {100 * row['fixed_recall_fs']:.1f}% / {100 * row['fixed_fs_fs']:.1f}%\n"
              f"  clause {100 * row['clause']:.1f}%  slip {100 * row['slip']:.1f}%  word {100 * row['word']:.1f}%  initials {100 * row['initials']:.1f}%"
              f"  en pinyin-like FS {100 * row['en_pinyin_like_fs']:.1f}%  ({row['minutes']:.1f} min)")


if __name__ == "__main__":
    main()
