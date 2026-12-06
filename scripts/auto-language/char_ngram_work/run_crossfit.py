"""Writes prediction files for a char_ngram detector that trains on dev streams, with
cross-fitted dev scores.

Why: score.py sets every threshold on the dev scores. A model trained on dev streams scores those
same streams in-sample, so the dev thresholds come out too low for unseen text. tune.py measured
2.2% to 2.8% English false switches on held-out dev folds at the nominal 1% target.

What this runner does instead:
- dev half: K folds by source, as in tune.py. Each dev stream is scored by a model fit on the other
  K - 1 folds. So the dev scores, and the thresholds set on them, come from unseen text.
- test half (--split both): one model fit on all dev cases, the same model run_detector.py fits.

The file formats match run_detector.py: predictions/<name>.<split>.tsv with "id<TAB>k<TAB>p" (p
written with repr) and predictions/<name>.<split>.meta.json. The meta file adds "dev_scores",
"folds", "ngram_counts" and "size_bytes_float32".

Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/char_ngram_work/run_crossfit.py \
        detectors.char_ngram:CharNgramN4Aug --split dev
"""
import argparse
import json
import math
import os
import statistics
import sys
import time
import zlib
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import benchmark
import run_detector
from detectors import char_ngram as cn


def fold_of(case: dict, folds: int) -> int:
    return zlib.crc32(case["source"].encode("utf-8")) % folds


def predict(detector, cases: list[dict], timings: list[int]) -> dict:
    lines = {}
    for case in cases:
        stream = case["stream"]
        rows = []
        for k in range(1, len(stream) + 1):
            start = time.perf_counter_ns()
            value = detector.p_chinese(stream[:k])
            timings.append(time.perf_counter_ns() - start)
            rows.append(f"{case['id']}\t{k}\t{run_detector.checked_probability(value, case['id'], k)!r}\n")
        lines[case["id"]] = rows
    return lines


def write(name: str, split: str, cases: list[dict], lines: dict, meta: dict, timings: list[int]) -> None:
    benchmark.PREDICTIONS_DIR.mkdir(exist_ok=True)
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.tsv"
    partial = path.with_suffix(".tsv.partial")
    with partial.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            output.writelines(lines[case["id"]])
    os.replace(partial, path)
    meta = {**meta, "split": split, "calls": len(timings),
            "us_per_call": sum(timings) / len(timings) / 1000.0,
            "us_per_call_median": statistics.median(timings) / 1000.0,
            "us_per_call_p99": sorted(timings)[int(0.99 * (len(timings) - 1))] / 1000.0}
    meta_path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.name}: {len(cases)} streams, {len(timings)} calls, {meta['us_per_call']:.2f} us per call")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("detector", help="module:Class, a char_ngram detector")
    parser.add_argument("--split", required=True, choices=["dev", "both"])
    parser.add_argument("--folds", type=int, default=4)
    arguments = parser.parse_args()

    full = run_detector.load_detector(arguments.detector)
    if not isinstance(full, cn.CharNgram) or not full.use_dev:
        raise SystemExit(f"{arguments.detector}: cross-fitting is for char_ngram detectors that train on dev streams")
    dev_cases = benchmark.load_cases("dev")
    start = time.perf_counter()
    full.fit(dev_cases)
    fit_seconds = time.perf_counter() - start
    float_size = sum(len(cn.serialise(model_for_size, None)) for model_for_size in (full.english, full.pinyin)) + 8
    base_meta = {"name": full.name, "detector": arguments.detector, "written_by": "char_ngram_work/run_crossfit.py",
                 "size_bytes": full.size_bytes(), "size_bytes_float32": float_size, "ngram_counts": full.ngram_counts,
                 "training_sizes": full.training_sizes, "fit_seconds": fit_seconds, "folds": arguments.folds}
    print(f"{full.name}: fit on all dev in {fit_seconds:.1f} s, ships {full.size_bytes():,} bytes "
          f"(float32 values would take {float_size:,}), n-grams {full.ngram_counts}")

    lines, timings = {}, []
    for fold in range(arguments.folds):
        detector = run_detector.load_detector(arguments.detector)
        detector.fit([case for case in dev_cases if fold_of(case, arguments.folds) != fold])
        lines.update(predict(detector, [case for case in dev_cases if fold_of(case, arguments.folds) == fold], timings))
        print(f"  fold {fold}: {detector.size_bytes():,} bytes")
    write(full.name, "dev", dev_cases, lines,
          {**base_meta, "dev_scores": f"out-of-fold: {arguments.folds} folds grouped by source; each dev stream is "
                                      f"scored by a model fit on the other {arguments.folds - 1} folds"}, timings)

    if arguments.split == "both":
        test_cases = benchmark.load_cases("test")
        timings = []
        lines = predict(full, test_cases, timings)
        write(full.name, "test", test_cases, lines, {**base_meta, "test_scores": "one model fit on all dev cases"}, timings)


if __name__ == "__main__":
    main()
