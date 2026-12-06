"""Tunes the logistic regression variant on dev with grouped 5-fold out-of-fold predictions.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn python scripts/auto-language/discriminative_work/tune_lr.py
"""
import argparse
import itertools
import json
import time

import numpy as np

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D


def build(cases, hash_bits, ngram_max, use_words):
    featurizer = D.PrefixFeaturizer(hash_bits, ngram_max, use_words)
    streams = [case["stream"][:common.scored_length(case["stream"])] for case in cases]
    start = time.perf_counter()
    matrix, ranges = featurizer.stream_matrix(streams)
    print(f"featurized {matrix.shape[0]} prefixes, {matrix.nnz} nonzeros, bits {hash_bits}, n {ngram_max}, words {use_words}: "
          f"{time.perf_counter() - start:.1f} s", flush=True)
    labels = np.concatenate([np.full(len(s), case["language"] == "zh", dtype=np.int8) for s, case in zip(streams, cases)])
    return featurizer, matrix, ranges, labels, streams


def run(cases, built, C, first_space_weight, normalize, in_sample=False):
    featurizer, matrix, ranges, labels, streams = built
    weights = np.concatenate([D.prefix_weights(s, first_space_weight, 1.0) for s in streams])
    if normalize:
        from sklearn.preprocessing import normalize as row_normalize
        matrix = row_normalize(matrix)
    folds = np.array([common.fold_of(case) for case in cases])
    row_fold = np.concatenate([np.full(end - start, fold) for (start, end), fold in zip(ranges, folds)])
    logits = np.zeros(matrix.shape[0])
    for fold in range(common.FOLDS):
        train = row_fold != fold
        coef, intercept = D.fit_logistic(matrix[train], labels[train], weights[train], C)
        coef = coef.astype(np.float16).astype(np.float64)
        logits[~train] = matrix[~train] @ coef + intercept
    oof = {case["id"]: 1 / (1 + np.exp(-logits[start:end] / D.SCORE_TEMPERATURE)) for case, (start, end) in zip(cases, ranges)}
    result, thresholds = common.evaluate(cases, oof)
    line = common.headline(result)
    gap = ""
    if in_sample:
        coef, intercept = D.fit_logistic(matrix, labels, weights, C)
        inside = matrix @ coef.astype(np.float16).astype(np.float64) + intercept
        ins = {case["id"]: 1 / (1 + np.exp(-inside[start:end] / D.SCORE_TEMPERATURE)) for case, (start, end) in zip(cases, ranges)}
        _, in_thresholds = common.evaluate(cases, ins)
        at_in, _ = common.evaluate(cases, oof, in_thresholds)
        first = at_in["positions"]["first_space"]["targets"]["1%"]
        gap = (f"\n    in-sample thresholds applied to out-of-fold numbers: first space recall {first['pinyin_recall']:.3f}, "
               f"false switches {first['english_false_switch']:.4f}; policy {at_in['policy']['pinyin_recall']:.3f}/"
               f"{at_in['policy']['english_false_switch']:.4f}")
    return line + gap, result, oof


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--grid", default="base")
    parser.add_argument("--dump", default="")
    arguments = parser.parse_args()
    cases = benchmark.load_cases("dev")
    if arguments.grid == "base":
        configs = [(18, 5, False, 1.0, 4.0, False)]
    elif arguments.grid == "c":
        configs = [(18, 5, False, C, 4.0, norm) for C, norm in itertools.product([0.1, 0.3, 1.0, 3.0], [False, True])]
    elif arguments.grid == "weight":
        configs = [(18, 5, False, 1.0, w, False) for w in (1.0, 2.0, 4.0, 8.0, 16.0)]
    elif arguments.grid == "words":
        configs = [(18, 5, True, 1.0, 4.0, False)]
    elif arguments.grid == "bits":
        configs = [(bits, n, False, 1.0, 4.0, False) for bits, n in ((14, 5), (16, 5), (18, 4), (18, 3), (20, 5))]
    else:
        configs = json.loads(arguments.grid)
    built_cache = {}
    for config_index, (hash_bits, ngram_max, use_words, C, w, normalize) in enumerate(configs):
        key = (hash_bits, ngram_max, use_words)
        if key not in built_cache:
            built_cache.clear()
            built_cache[key] = build(cases, *key)
        start = time.perf_counter()
        line, _, oof = run(cases, built_cache[key], C, w, normalize, in_sample=(arguments.grid in ("base", "words")))
        if arguments.dump:
            common.dump(f"{arguments.dump}_{config_index}", oof)
        print(f"bits {hash_bits} n {ngram_max} words {use_words} C {C} fsw {w} norm {normalize} "
              f"({time.perf_counter() - start:.0f} s)\n    {line}", flush=True)


if __name__ == "__main__":
    main()
