"""Tunes the character GRU on dev with grouped 5-fold out-of-fold predictions.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with torch python scripts/auto-language/discriminative_work/tune_gru.py --configs '[{...}]'
Each config overrides keys of detectors.discriminative.GRU_SETTINGS.
"""
import argparse
import json
import time

import numpy as np

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D


def batch_logits(module, cases, settings):
    """Logits for every scored prefix of these cases, with float16-rounded weights."""
    import torch
    with torch.no_grad():
        for parameter in module.parameters():
            parameter.copy_(parameter.half().float())
        ids, extra, _, _ = D.gru_batch_tensors(cases, settings)
        module.eval()
        logits = module(torch.from_numpy(ids), torch.from_numpy(extra)).numpy()
    return {case["id"]: logits[row, :D.training_length(case["stream"])] for row, case in enumerate(cases)}


def out_of_fold(cases, settings, verbose=False):
    folds = np.array([common.fold_of(case) for case in cases])
    logits = {}
    epochs = []
    for fold in range(common.FOLDS):
        train = [case for case, f in zip(cases, folds) if f != fold]
        held = [case for case, f in zip(cases, folds) if f == fold]
        module, best_epoch, best_loss = D.train_gru(train, settings, log=print if verbose else None)
        epochs.append(best_epoch)
        logits.update(batch_logits(module, held, settings))
    oof = {key: 1 / (1 + np.exp(-value / D.SCORE_TEMPERATURE)) for key, value in logits.items()}
    return oof, epochs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", default="[{}]")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--in-sample", action="store_true")
    parser.add_argument("--dump", default="")
    arguments = parser.parse_args()
    cases = benchmark.load_cases("dev")
    for override in json.loads(arguments.configs):
        settings = dict(D.GRU_SETTINGS, **override)
        start = time.perf_counter()
        oof, epochs = out_of_fold(cases, settings, arguments.verbose)
        result, _ = common.evaluate(cases, oof)
        if arguments.dump:
            common.dump(f"{arguments.dump}_{json.loads(arguments.configs).index(override)}", oof)
        params = sum(p.numel() for p in D.make_gru_module(settings).parameters())
        line = common.headline(result)
        if arguments.in_sample:
            module, _, _ = D.train_gru(cases, settings)
            inside = {key: 1 / (1 + np.exp(-value / D.SCORE_TEMPERATURE)) for key, value in batch_logits(module, cases, settings).items()}
            _, in_thresholds = common.evaluate(cases, inside)
            at_in, _ = common.evaluate(cases, oof, in_thresholds)
            first = at_in["positions"]["first_space"]["targets"]["1%"]
            line += (f"\n    in-sample thresholds applied to out-of-fold numbers: first space recall {first['pinyin_recall']:.3f}, "
                     f"false switches {first['english_false_switch']:.4f}")
        print(f"{override} params {params} epochs {epochs} ({time.perf_counter() - start:.0f} s)\n    {line}", flush=True)


if __name__ == "__main__":
    main()
