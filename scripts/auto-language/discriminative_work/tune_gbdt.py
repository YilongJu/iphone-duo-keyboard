"""Tunes the LightGBM variant on dev with grouped 5-fold out-of-fold predictions.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn --with lightgbm python scripts/auto-language/discriminative_work/tune_gbdt.py --configs '[{...}]'
Each config overrides keys of detectors.discriminative.GBDT_SETTINGS.
"""
import argparse
import json
import time

import numpy as np

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", default="[{}]")
    parser.add_argument("--dump", default="")
    arguments = parser.parse_args()
    cases = benchmark.load_cases("dev")
    built = {}
    for override in json.loads(arguments.configs):
        settings = dict(D.GBDT_SETTINGS, **override)
        key = (settings["hash_bits"], settings["ngram_max"], settings["use_words"], settings["use_lexicon"], settings["first_space_weight"])
        if key not in built:
            built.clear()
            featurizer = D.featurizer_for(settings)
            built[key] = D.training_rows(featurizer, cases, settings["first_space_weight"])
        matrix, labels, weights, ranges = built[key]
        start = time.perf_counter()
        folds = np.array([common.fold_of(case) for case in cases])
        row_fold = np.concatenate([np.full(end - begin, fold) for (begin, end), fold in zip(ranges, folds)])
        logits = np.zeros(matrix.shape[0])
        rounds, sizes = [], []
        for fold in range(common.FOLDS):
            train_cases = [case for case, f in zip(cases, folds) if f != fold]
            train_rows = row_fold != fold
            train_ranges = [r for r, f in zip(ranges, folds) if f != fold]
            # Ranges of the training cases inside the training rows.
            offsets, position = [], 0
            for begin, end in train_ranges:
                offsets.append((position, position + end - begin))
                position += end - begin
            held = D.rows_held_out(train_cases, offsets, "gbdt")
            booster = D.fit_lightgbm(matrix[train_rows], labels[train_rows], weights[train_rows], held, settings)
            rounds.append(booster.best_iteration)
            sizes.append(D.lightgbm_tree_bytes(booster))
            logits[~train_rows] = booster.predict(matrix[~train_rows], raw_score=True, num_iteration=booster.best_iteration)
        oof = {case["id"]: 1 / (1 + np.exp(-logits[begin:end] / D.SCORE_TEMPERATURE)) for case, (begin, end) in zip(cases, ranges)}
        result, _ = common.evaluate(cases, oof)
        if arguments.dump:
            common.dump(f"{arguments.dump}_{json.loads(arguments.configs).index(override)}", oof)
        print(f"{override} rounds {rounds} tree bytes {sizes} ({time.perf_counter() - start:.0f} s)\n    {common.headline(result)}", flush=True)


if __name__ == "__main__":
    main()
