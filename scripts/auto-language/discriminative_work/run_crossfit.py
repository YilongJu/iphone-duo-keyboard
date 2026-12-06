"""Writes cross-fitted prediction files for a discriminative detector.

Why: score.py sets every threshold on the dev predictions. A detector that trains on dev scores
its own training streams lower than streams it has not seen. On dev out-of-fold numbers, the
first-space threshold set on in-sample dev numbers let about 4% of English streams switch
instead of 1%. So the dev threshold would be too low for the test half.

What this runner writes, in the same format as run_detector.py:
    predictions/<name>.dev.tsv   out-of-fold: dev is split into 5 folds by a fixed hash of the
                                 source (tune_common.fold_of). Each dev stream gets its numbers
                                 from the model fitted on the other 4 folds.
    predictions/<name>.test.tsv  from one model fitted on all of dev. These numbers depend only
                                 on the prefix and that model.
Every model is the detector class itself, fitted with fit() and called through p_chinese().
size_bytes comes from the model fitted on all of dev.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn [--with lightgbm] [--with torch] \
        python scripts/auto-language/discriminative_work/run_crossfit.py detectors.discriminative:DiscriminativeLR --split dev
--split dev writes the dev files only; --split both also writes the test files.
"""
import argparse
import json
import os
import statistics
import time

import tune_common as common
import benchmark
import run_detector


def predict(detector, cases):
    """p for every prefix of every case, and the time of each call in nanoseconds."""
    values, timings = {}, []
    for case in cases:
        stream = case["stream"]
        stream_values = []
        for k in range(1, len(stream) + 1):
            start = time.perf_counter_ns()
            value = detector.p_chinese(stream[:k])
            timings.append(time.perf_counter_ns() - start)
            stream_values.append(run_detector.checked_probability(value, case["id"], k))
        values[case["id"]] = stream_values
    return values, timings


def model_facts(detector) -> dict:
    facts = {"settings": getattr(detector, "settings", None)}
    for attribute in ("epochs", "held_loss", "rounds", "parameter_count"):
        if hasattr(detector, attribute):
            facts[attribute] = getattr(detector, attribute)
    return facts


def write(name, split, spec, cases, values, timings, size, fit_seconds, extra):
    benchmark.PREDICTIONS_DIR.mkdir(exist_ok=True)
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.tsv"
    partial = path.with_suffix(".tsv.partial")
    with partial.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            for k, value in enumerate(values[case["id"]], start=1):
                output.write(f"{case['id']}\t{k}\t{value!r}\n")
    os.replace(partial, path)
    meta = {"name": name, "split": split, "detector": spec, "written_by": "discriminative_work/run_crossfit.py",
            "size_bytes": size, "calls": len(timings),
            "us_per_call": sum(timings) / len(timings) / 1000.0,
            "us_per_call_median": statistics.median(timings) / 1000.0,
            "us_per_call_p99": sorted(timings)[int(0.99 * (len(timings) - 1))] / 1000.0,
            "fit_seconds": fit_seconds}
    meta.update(extra)
    meta_path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.name}: {len(cases)} streams, {len(timings)} calls, {meta['us_per_call']:.2f} us per call", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("detector", help="module:Class, importable from scripts/auto-language")
    parser.add_argument("--split", required=True, choices=["dev", "both"])
    arguments = parser.parse_args()

    dev = benchmark.load_cases("dev")
    full = run_detector.load_detector(arguments.detector)
    name = full.name
    start = time.perf_counter()
    full.fit(dev)
    full_seconds = time.perf_counter() - start
    size = full.size_bytes()
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise SystemExit(f"size_bytes() returned {size!r}")
    print(f"{name}: full model fit on all dev in {full_seconds:.1f} s, ships {size} bytes, {model_facts(full)}", flush=True)

    folds = [common.fold_of(case) for case in dev]
    dev_values, dev_timings, fold_facts, fold_seconds = {}, [], [], []
    for fold in range(common.FOLDS):
        model = run_detector.load_detector(arguments.detector)
        start = time.perf_counter()
        model.fit([case for case, f in zip(dev, folds) if f != fold])
        fold_seconds.append(time.perf_counter() - start)
        fold_facts.append(model_facts(model))
        values, timings = predict(model, [case for case, f in zip(dev, folds) if f == fold])
        dev_values.update(values)
        dev_timings.extend(timings)
        print(f"  fold {fold}: fit in {fold_seconds[-1]:.1f} s, {fold_facts[-1]}", flush=True)
    write(name, "dev", arguments.detector, dev, dev_values, dev_timings, size, full_seconds,
          {"dev_numbers": "out-of-fold: 5 folds by a hash of the source; each stream scored by the model fitted on the other 4 folds",
           "fold_fit_seconds": fold_seconds, "fold_models": fold_facts, "full_model": model_facts(full)})
    if arguments.split == "both":
        test = benchmark.load_cases("test")
        values, timings = predict(full, test)
        write(name, "test", arguments.detector, test, values, timings, size, full_seconds,
              {"test_numbers": "one model fitted on all of dev", "full_model": model_facts(full)})


if __name__ == "__main__":
    main()
