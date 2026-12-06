"""Helpers for tuning the discriminative detectors on the dev half only.

Tuning uses out-of-fold predictions: dev is split into 5 folds by a fixed hash of the source
(a Tatoeba id or a web source), a model trains on 4 folds and predicts the 5th. The scorer's own
Half, dev_thresholds and score_half then score the out-of-fold numbers, so a threshold is set on
predictions the model did not train on.

Only the prefixes the scorer reads get a number: k = 1 to max(second space, 10). Other prefixes
get 0, which the scorer never reads.
"""
import sys
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True

import benchmark  # noqa: E402
import score  # noqa: E402

FOLDS = 5


def fold_of(case: dict) -> int:
    return zlib.crc32(("fold" + case["source"]).encode("utf-8")) % FOLDS


def scored_length(stream: str) -> int:
    """The prefixes the scorer reads: k = 1 to max(second space, 10), within the stream."""
    return min(len(stream), max(benchmark.second_space_k(stream), 10))


def full_predictions(cases: list[dict], partial: dict) -> dict:
    """Pads each stream's numbers with 0 up to the stream length."""
    out = {}
    for case in cases:
        values = np.zeros(len(case["stream"]))
        given = partial[case["id"]]
        values[:len(given)] = given
        out[case["id"]] = values
    return out


def evaluate(cases: list[dict], predictions: dict, thresholds: dict | None = None) -> tuple[dict, dict]:
    half = score.Half(cases, full_predictions(cases, predictions))
    if thresholds is None:
        thresholds = score.dev_thresholds(half)
    return score.score_half(half, thresholds), thresholds


def dump(tag: str, predictions: dict) -> None:
    """Saves out-of-fold numbers to oof/<tag>.pkl for error analysis and ensembles."""
    import pickle
    folder = HERE / "oof"
    folder.mkdir(exist_ok=True)
    with (folder / f"{tag}.pkl").open("wb") as handle:
        pickle.dump(predictions, handle)


def load_dump(tag: str) -> dict:
    import pickle
    with (HERE / "oof" / f"{tag}.pkl").open("rb") as handle:
        return pickle.load(handle)


def headline(result: dict) -> str:
    positions = result["positions"]
    policy = result["policy"]
    groups = result["groups"]

    def recall(position, target="1%"):
        return positions[position]["targets"][target]["pinyin_recall"]

    def rate(group):
        return groups[group]["positions"]["first_space"]["rate"]["1%"]

    return (f"AUC fs {positions['first_space']['auc']:.4f} | recall@1% fs {recall('first_space'):.3f} "
            f"(fsr {positions['first_space']['targets']['1%']['english_false_switch']:.4f}) "
            f"@0.5% {recall('first_space', '0.5%'):.3f} | k3 {recall('3'):.3f} k5 {recall('5'):.3f} "
            f"| ss {recall('second_space'):.3f} | policy {policy['pinyin_recall']:.3f}/{policy['english_false_switch']:.4f} "
            f"early {policy['pinyin_early_switch_rate']:.3f} letters {policy['letters_median']} "
            f"| clause {rate('zh_clause'):.3f} slip {rate('zh_clause_slip'):.3f} words {rate('zh_word_commit'):.3f} "
            f"initials {rate('zh_initials'):.3f} | en_pinyinlike fsr {rate('en_first_segment_parses_as_pinyin'):.4f}")
