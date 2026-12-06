"""Tunes the char_ngram detectors on the dev half only, with grouped cross-validation.

A model trained on dev streams and scored on the same streams gives optimistic numbers, and its
dev thresholds come out too low for unseen streams. So this script splits dev into K folds by
source (one Tatoeba sentence or one domain document stays in one fold). Each fold is scored by a
model trained on the other folds, which gives out-of-fold scores for every dev stream. The script
then runs the benchmark scorer's own functions (score.Half, dev_thresholds, score_half) on those
scores. A variant without dev training needs one fit, and its dev scores are already unseen text.

With --transfer, the script also fits on all of dev, sets the thresholds on those in-sample scores
(as the official pipeline does), and applies them to the out-of-fold scores. The English
false-switch rate there estimates what the official test run will show.

Run from the worktree root (at most 4 worker processes):
    PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/char_ngram_work/tune.py \
        --configs dev_n5 ext_n5 --folds 4 --workers 4 [--transfer]
"""
import argparse
import json
import math
import sys
import time
import zlib
from multiprocessing import Pool
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np

import benchmark
import score
from detectors import char_ngram as cn

OUT = HERE / "tuning"
EXT_EN = 400000
EXT_ZH = 400000

# Each configuration is a dict of CharNgram settings. Names describe the training text:
# dev = dev streams only, ext = external text only, mix = both; n = order; p = pruning threshold.
CONFIGS = {}
for order in (3, 4, 5, 6, 7):
    CONFIGS[f"dev_n{order}"] = {"order": order}
    CONFIGS[f"dev_n{order}_wb"] = {"order": order, "smoothing": "wb"}
    CONFIGS[f"ext_n{order}"] = {"order": order, "use_dev": False, "external_english_sentences": EXT_EN, "external_pinyin_streams": EXT_ZH}
    CONFIGS[f"mix_n{order}"] = {"order": order, "external_english_sentences": EXT_EN, "external_pinyin_streams": EXT_ZH}
    CONFIGS[f"mixzh_n{order}"] = {"order": order, "english_from_dev": False, "external_english_sentences": EXT_EN, "external_pinyin_streams": EXT_ZH}
    CONFIGS[f"dev_n{order}_float"] = {"order": order, "bits": None}


def add_config(name: str, base: str, **changes) -> None:
    CONFIGS[name] = {**CONFIGS[base], **changes}


SIZES = {"10k": 10000, "25k": 25000, "50k": 50000, "100k": 100000, "200k": 200000}
for order in (4, 5, 6):
    for label, size in SIZES.items():
        # Both external sets, only external English, only external Pinyin.
        add_config(f"mix{label}_n{order}", f"dev_n{order}", external_english_sentences=size, external_pinyin_streams=size)
        add_config(f"mixen{label}_n{order}", f"dev_n{order}", external_english_sentences=size)
        add_config(f"mixpy{label}_n{order}", f"dev_n{order}", external_pinyin_streams=size)
        add_config(f"mixzh{label}_n{order}", f"mixzh_n{order}", external_english_sentences=size, external_pinyin_streams=size)
        add_config(f"ext{label}_n{order}", f"ext_n{order}", external_english_sentences=size, external_pinyin_streams=size)
    for alpha in (0.5, 0.75):
        add_config(f"mix25k_a{alpha}_n{order}", f"mix25k_n{order}", external_alpha=alpha)
PRUNE = {"1e-8": 1e-8, "3e-8": 3e-8, "1e-7": 1e-7, "3e-7": 3e-7, "1e-6": 1e-6, "3e-6": 3e-6, "1e-5": 1e-5}
for base in list(CONFIGS):
    if base.startswith(("dev_n", "mix", "ext")) and not base.endswith(("_float", "_wb")):
        for label, threshold in PRUNE.items():
            add_config(f"{base}_p{label}", base, prune_threshold=threshold)
# Slipped copies of the clean dev streams.
for base in ("dev_n4", "dev_n5", "mixpy50k_n4", "mixpy50k_n4_p1e-6", "mixpy50k_n5_p1e-6", "mixpy100k_n4_p1e-6", "mixpy100k_n5_p1e-6", "mixpy25k_n4_p1e-6", "mixpy50k_n4_p3e-6", "mixpy50k_n4_p1e-5"):
    for copies in (1, 2):
        add_config(f"{base}_aug{copies}", base, augment_slips=copies)
# Slipped copies that hold only the slipped first segment and its space.
for base in ("mixpy50k_n4_p1e-6", "mixpy50k_n5_p1e-6"):
    for copies in (2, 4):
        add_config(f"{base}_augfirst{copies}", base, augment_slips=copies, augment_first_segment_only=True)


def fold_of(case: dict, folds: int) -> int:
    return zlib.crc32(case["source"].encode("utf-8")) % folds


def run_job(job):
    config_name, settings, fold, folds = job
    cases = benchmark.load_cases("dev")
    if fold == "all":
        train_cases, scored = cases, cases
    else:
        train_cases = [case for case in cases if fold_of(case, folds) != fold]
        scored = [case for case in cases if fold_of(case, folds) == fold]
    detector = cn.CharNgram(**settings)
    start = time.perf_counter()
    detector.fit(train_cases)
    fit_seconds = time.perf_counter() - start
    predictions = {}
    ratios = {}
    start = time.perf_counter()
    calls = 0
    for case in scored:
        stream = case["stream"]
        values = np.empty(len(stream))
        logs = np.empty(len(stream))
        for k in range(1, len(stream) + 1):
            values[k - 1] = detector.p_chinese(stream[:k])
            logs[k - 1] = detector._last[2] - detector._last[1]
            calls += 1
        predictions[case["id"]] = values
        ratios[case["id"]] = logs
    us_per_call = (time.perf_counter() - start) / calls * 1e6
    return {"config": config_name, "fold": fold, "predictions": predictions, "ratios": ratios,
            "size_bytes": detector.size_bytes(), "ngram_counts": detector.ngram_counts,
            "training_sizes": detector.training_sizes, "fit_seconds": fit_seconds, "us_per_call": us_per_call}


def headline(result: dict) -> dict:
    positions = result["positions"]
    groups = result["groups"]
    first = positions["first_space"]
    policy = result["policy"]
    row = {
        "auc_first_space": first["auc"],
        "recall_first_space_1pct": first["targets"]["1%"]["pinyin_recall"],
        "false_switch_first_space_1pct": first["targets"]["1%"]["english_false_switch"],
        "recall_first_space_0.5pct": first["targets"]["0.5%"]["pinyin_recall"],
        "recall_k3_1pct": positions["3"]["targets"]["1%"]["pinyin_recall"],
        "recall_k5_1pct": positions["5"]["targets"]["1%"]["pinyin_recall"],
        "auc_k3": positions["3"]["auc"],
        "policy_recall": policy["pinyin_recall"],
        "policy_false_switch": policy["english_false_switch"],
        "policy_early_false_switch": policy["english_early_false_switch"],
        "policy_letters_median": policy["letters_median"],
        "policy_letters_p90": policy["letters_p90"],
    }
    for group in ("zh_clause", "zh_clause_slip", "zh_word_commit", "zh_initials", "zh_first_segment_not_pinyin",
                  "en_tatoeba", "en_tatoeba_slip", "en_domain", "en_first_segment_parses_as_pinyin"):
        row[f"{group}_first_space_1pct"] = groups[group]["positions"]["first_space"]["rate"]["1%"]
    return row


def evaluate(cases: list[dict], predictions: dict, thresholds=None) -> tuple[dict, dict]:
    half = score.Half(cases, predictions)
    if thresholds is None:
        thresholds = score.dev_thresholds(half)
    return score.score_half(half, thresholds), thresholds


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--configs", nargs="+", required=True)
    parser.add_argument("--folds", type=int, default=4)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--transfer", action="store_true")
    arguments = parser.parse_args()
    if arguments.workers > 4:
        raise SystemExit("at most 4 workers")
    for name in arguments.configs:
        if name not in CONFIGS:
            raise SystemExit(f"unknown config {name!r}")
    cases = benchmark.load_cases("dev")
    jobs = []
    for name in arguments.configs:
        settings = CONFIGS[name]
        trains_on_dev = settings.get("use_dev", True)
        if trains_on_dev:
            jobs += [(name, settings, fold, arguments.folds) for fold in range(arguments.folds)]
            if arguments.transfer:
                jobs.append((name, settings, "all", arguments.folds))
        else:
            jobs.append((name, settings, "all", arguments.folds))
    print(f"{len(jobs)} jobs on {arguments.workers} workers", flush=True)
    outputs = {}
    with Pool(arguments.workers) as pool:
        for output in pool.imap_unordered(run_job, jobs):
            outputs.setdefault(output["config"], []).append(output)
            print(f"  done {output['config']} fold {output['fold']}: fit {output['fit_seconds']:.0f} s, "
                  f"{output['size_bytes']:,} bytes, {output['us_per_call']:.1f} us per call", flush=True)
    OUT.mkdir(exist_ok=True)
    for name in arguments.configs:
        settings = CONFIGS[name]
        parts = outputs[name]
        trains_on_dev = settings.get("use_dev", True)
        out_of_fold = [part for part in parts if part["fold"] != "all"] if trains_on_dev else parts
        predictions, ratios = {}, {}
        for part in out_of_fold:
            predictions.update(part["predictions"])
            ratios.update(part["ratios"])
        result, thresholds = evaluate(cases, predictions)
        summary = {"config": name, "settings": settings, "folds": arguments.folds if trains_on_dev else 0,
                   "out_of_fold": headline(result),
                   "size_bytes_median_fold": int(np.median([part["size_bytes"] for part in out_of_fold])),
                   "us_per_call": float(np.mean([part["us_per_call"] for part in out_of_fold])),
                   "ngram_counts": out_of_fold[0]["ngram_counts"]}
        # The log-ratio at the first-space 1% threshold, for the prior: p >= 0.5 there when prior = -ratio.
        temperature = settings.get("temperature", cn.CharNgram.temperature)
        prior_used = settings.get("prior", cn.CharNgram.prior)
        t = thresholds["first_space"]["1%"]
        summary["ratio_at_first_space_1pct"] = temperature * math.log(t / (1 - t)) - prior_used if 0 < t < 1 else None
        everything = [part for part in parts if part["fold"] == "all"]
        if trains_on_dev and everything:
            full = everything[0]
            in_sample, in_thresholds = evaluate(cases, full["predictions"])
            transferred, _ = evaluate(cases, predictions, in_thresholds)
            summary["in_sample"] = headline(in_sample)
            summary["in_sample_thresholds_on_out_of_fold"] = headline(transferred)
            summary["size_bytes_full"] = full["size_bytes"]
            summary["ngram_counts_full"] = full["ngram_counts"]
        elif not trains_on_dev:
            summary["size_bytes_full"] = parts[0]["size_bytes"]
        (OUT / f"{name}.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
        np.savez_compressed(OUT / f"{name}.oof.npz", **{case_id: values for case_id, values in ratios.items()})
        print_summary(summary)


def pct(value):
    return "   -  " if value is None else f"{100 * value:5.1f}%"


def print_summary(summary: dict) -> None:
    row = summary["out_of_fold"]
    print(f"\n== {summary['config']} (out-of-fold, {summary['folds']} folds): size {summary.get('size_bytes_full', summary['size_bytes_median_fold']):,} bytes, "
          f"{summary['us_per_call']:.1f} us/call, n-grams {summary.get('ngram_counts_full', summary['ngram_counts'])}")
    def line(label, row):
        print(f"  {label:34s} AUC fs {row['auc_first_space']:.3f} | recall@1% fs {pct(row['recall_first_space_1pct'])} "
              f"(FS {pct(row['false_switch_first_space_1pct'])}) | @0.5% {pct(row['recall_first_space_0.5pct'])} | k3 {pct(row['recall_k3_1pct'])} "
              f"k5 {pct(row['recall_k5_1pct'])} | policy {pct(row['policy_recall'])} FS {pct(row['policy_false_switch'])} "
              f"letters {row['policy_letters_median']}/{row['policy_letters_p90']}")
        print(f"  {'':34s} clause {pct(row['zh_clause_first_space_1pct'])} slip {pct(row['zh_clause_slip_first_space_1pct'])} "
              f"word {pct(row['zh_word_commit_first_space_1pct'])} initials {pct(row['zh_initials_first_space_1pct'])} | "
              f"en_tat {pct(row['en_tatoeba_first_space_1pct'])} en_slip {pct(row['en_tatoeba_slip_first_space_1pct'])} "
              f"en_dom {pct(row['en_domain_first_space_1pct'])} en_pinyinlike {pct(row['en_first_segment_parses_as_pinyin_first_space_1pct'])}")
    line("out-of-fold", row)
    if "in_sample" in summary:
        line("in-sample (fit on all dev)", summary["in_sample"])
        line("in-sample thresholds, OOF scores", summary["in_sample_thresholds_on_out_of_fold"])
    if summary.get("ratio_at_first_space_1pct") is not None:
        print(f"  log-ratio at the first-space 1% threshold: {summary['ratio_at_first_space_1pct']:.3f}")


if __name__ == "__main__":
    main()
