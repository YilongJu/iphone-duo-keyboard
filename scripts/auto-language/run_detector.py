"""Runs one detector over the benchmark streams and writes its prediction files.

The runner creates the detector with no arguments and fits it on cases/dev.jsonl, whichever half
it then predicts. The runner calls p_chinese() on every prefix of every stream, k = 1 to the
stream length, and writes these two files per half:
    predictions/<name>.<split>.tsv        one line per prefix: id <TAB> k <TAB> p_chinese
    predictions/<name>.<split>.meta.json  size_bytes, microseconds per call, call count, fit time

Usage, from the worktree root:
    PYTHONUTF8=1 uv run python scripts/auto-language/run_detector.py detectors.pinyin_parse:PinyinParse --split dev
--split dev predicts the dev half only (for tuning); test or both read the test half.
"""
import argparse
import importlib
import json
import math
import os
import re
import statistics
import time

import benchmark

NAME = re.compile(r"[A-Za-z0-9_]+")


def load_detector(spec: str):
    if spec.count(":") != 1:
        raise SystemExit(f"detector {spec!r} must look like module:Class, e.g. detectors.pinyin_parse:PinyinParse")
    module_name, class_name = spec.split(":")
    detector = getattr(importlib.import_module(module_name), class_name)()
    if not isinstance(detector.name, str) or not NAME.fullmatch(detector.name) or detector.name == "summary":
        raise SystemExit(f"{spec}: name {detector.name!r} must be letters, digits and underscores, and not 'summary'")
    return detector


def checked_probability(value, case_id: str, k: int) -> float:
    probability = float(value)
    if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
        raise SystemExit(f"{case_id} k={k}: p_chinese returned {value!r}, which is not a number from 0 to 1")
    return probability


def predict(detector, split: str, spec: str, size: int, fit_seconds: float) -> None:
    cases = benchmark.load_cases(split)
    benchmark.PREDICTIONS_DIR.mkdir(exist_ok=True)
    path = benchmark.PREDICTIONS_DIR / f"{detector.name}.{split}.tsv"
    partial = path.with_suffix(".tsv.partial")
    timings = []
    with partial.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            stream = case["stream"]
            for k in range(1, len(stream) + 1):
                prefix = stream[:k]
                start = time.perf_counter_ns()
                value = detector.p_chinese(prefix)
                timings.append(time.perf_counter_ns() - start)
                # repr() writes the shortest text that reads back as the same float, so no two
                # different numbers become tied in the file.
                output.write(f"{case['id']}\t{k}\t{checked_probability(value, case['id'], k)!r}\n")
    os.replace(partial, path)
    meta = {
        "name": detector.name, "split": split, "detector": spec, "written_by": "run_detector.py",
        "size_bytes": size, "calls": len(timings),
        "us_per_call": sum(timings) / len(timings) / 1000.0,
        "us_per_call_median": statistics.median(timings) / 1000.0,
        "us_per_call_p99": sorted(timings)[int(0.99 * (len(timings) - 1))] / 1000.0,
        "fit_seconds": fit_seconds,
    }
    meta_path = benchmark.PREDICTIONS_DIR / f"{detector.name}.{split}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.name}: {len(cases)} streams, {len(timings)} calls, {meta['us_per_call']:.2f} us per call "
          f"(median {meta['us_per_call_median']:.2f}, 99th percentile {meta['us_per_call_p99']:.2f})")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("detector", help="module:Class, importable from scripts/auto-language")
    parser.add_argument("--split", required=True, choices=["dev", "test", "both"])
    arguments = parser.parse_args()

    detector = load_detector(arguments.detector)
    start = time.perf_counter()
    detector.fit(benchmark.load_cases("dev"))
    fit_seconds = time.perf_counter() - start
    size = detector.size_bytes()
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise SystemExit(f"{arguments.detector}: size_bytes() returned {size!r}, expected a whole number of bytes")
    print(f"{detector.name}: fit on dev in {fit_seconds:.1f} s, ships {size} bytes")
    splits = ["dev", "test"] if arguments.split == "both" else [arguments.split]
    for split in splits:
        predict(detector, split, arguments.detector, size, fit_seconds)


if __name__ == "__main__":
    main()
