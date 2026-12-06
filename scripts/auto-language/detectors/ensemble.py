"""Ensemble detectors: a logistic stack of the p values of two or three base detectors.

What a variant computes for one prefix:
    z_m        the log odds of base detector m at this prefix (p clipped to [1e-12, 1 - 1e-12])
    r_m        "sticky" variants only: the highest z_m over this prefix and every shorter prefix,
               so evidence seen earlier in the sentence keeps counting
    p          sigmoid(stack logit / 8), where the stack logit comes from one of two logistic
               models: the closed model for a prefix that ends with a space, and the open model
               for any other prefix. "length" variants give the closed model one set of weights
               per length bin of the segment the space has just ended.
The scorer uses only the order of p. Dividing by 8 keeps confident values apart (no p of 1.0).

Training rows (dev only):
    closed model   the prefix that ends with the first space, one row per stream that has a space
    open model     every prefix before the first space (the whole stream when it has no space),
                   each row weighted 1 / (rows of its stream), so every stream counts once

Why the files come from this script and not from run_detector.py:
    The base detectors' dev files are out of sample: char_ngram_n4_aug and discriminative_gbdt_lex
    are cross-fitted by their authors, and lexicon_bayes learns only a few dozen numbers on dev.
    The stack learns its weights from those dev numbers, so its own dev numbers must also be out of
    sample. This script splits dev into 5 folds by a fixed hash of the source (one source stays in
    one fold) and scores each fold with the stack fitted on the other 4 folds.
    The test file uses one stack fitted on all of dev, applied to the base test files. Those come
    from base models fitted on all of dev, so test p depends only on the prefix and fitted state.
    On dev, one prefix can get different numbers in different streams, as with the cross-fitted
    base detectors.

The deployable form of a variant runs its base detectors in the keyboard and applies the stored
weights. size_bytes is the sum of the base sizes plus 4 bytes per stack weight. us_per_call is the
sum of the base detectors' mean us_per_call on the same half (their meta files), plus the measured
mean time of the stack itself per prefix.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/detectors/ensemble.py --split dev
    PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/detectors/ensemble.py --split both ensemble_cn_lb
--split dev writes the dev files of every variant named (all variants when none is named).
--split both also writes the test files. Run it only after the dev decision.
"""
import argparse
import json
import math
import os
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

import benchmark  # noqa: E402
import score  # noqa: E402

FOLDS = 5
TEMPERATURE = 8.0
CLIP = 1e-12
# Length bins of the segment a space has just ended, for the "length" variants: 1-2, 3-4, 5-7, 8+ letters.
LENGTH_EDGES = (3, 5, 8)
REGULARIZATION_C = 1.0

CN, LB, GL = "char_ngram_n4_aug", "lexicon_bayes", "discriminative_gbdt_lex"
GRU, RG = "discriminative_gru", "rules_g_chinese_words"
VARIANTS = {
    "ensemble_cn_sticky": {"bases": [CN], "sticky": True, "length": False},
    "ensemble_cn_lb": {"bases": [CN, LB], "sticky": False, "length": False},
    "ensemble_cn_gl": {"bases": [CN, GL], "sticky": False, "length": False},
    "ensemble_cn_gru": {"bases": [CN, GRU], "sticky": False, "length": False},
    "ensemble_cn_rules": {"bases": [CN, RG], "sticky": False, "length": False},
    "ensemble_top3": {"bases": [CN, GL, LB], "sticky": False, "length": False},
    "ensemble_top3_sticky": {"bases": [CN, GL, LB], "sticky": True, "length": False},
    "ensemble_top3_length": {"bases": [CN, GL, LB], "sticky": False, "length": True},
}


def fold_of(source: str) -> int:
    return zlib.crc32(source.encode("utf-8")) % FOLDS


def logit(p: np.ndarray) -> np.ndarray:
    clipped = np.clip(p, CLIP, 1.0 - CLIP)
    return np.log(clipped) - np.log1p(-clipped)


def length_bin(length: int) -> int:
    return sum(length >= edge for edge in LENGTH_EDGES)


class StreamTable:
    """Per stream: the base log odds at every prefix, the running highest log odds, and which
    prefixes end with a space."""

    def __init__(self, cases: list[dict], halves: dict, bases: list[str]):
        self.cases = cases
        self.z, self.r, self.closed, self.segment_length = [], [], [], []
        for index, case in enumerate(cases):
            stream = case["stream"]
            z = np.column_stack([logit(halves[base].values[index]) for base in bases])
            self.z.append(z)
            self.r.append(np.maximum.accumulate(z, axis=0))
            self.closed.append(np.array([character == " " for character in stream]))
            lengths = np.array([len(benchmark.current_segment(stream[:k])) for k in range(1, len(stream) + 1)])
            self.segment_length.append(lengths)
        self.is_chinese = np.array([case["language"] == "zh" for case in cases])
        self.first_space = np.array([benchmark.first_space_k(case["stream"]) for case in cases])


class Stack:
    """The closed and open logistic models of one variant."""

    def __init__(self, variant: dict):
        self.bases = variant["bases"]
        self.sticky = variant["sticky"]
        self.length = variant["length"]
        self.closed_model = None
        self.open_model = None

    def features(self, z: np.ndarray, r: np.ndarray, lengths: np.ndarray, closed: bool) -> np.ndarray:
        parts = [z]
        if self.sticky:
            parts.append(r)
        x = np.hstack(parts)
        if closed and self.length:
            bins = np.array([length_bin(int(length)) for length in lengths])
            onehot = np.eye(len(LENGTH_EDGES) + 1)[bins]
            # One copy of the features per bin, zero outside the row's bin, plus one intercept per bin
            # (the first bin's intercept is the model intercept).
            x = np.hstack([x * onehot[:, [b]] for b in range(onehot.shape[1])] + [onehot[:, 1:]])
        return x

    def rows(self, table: StreamTable, indexes: np.ndarray):
        closed_x, closed_y, open_x, open_y, open_w = [], [], [], [], []
        for index in indexes:
            z, r, lengths = table.z[index], table.r[index], table.segment_length[index]
            label = int(table.is_chinese[index])
            k = table.first_space[index]
            if table.closed[index][k - 1]:
                closed_x.append(self.features(z[k - 1:k], r[k - 1:k], lengths[k - 1:k], closed=True))
                closed_y.append(label)
                open_end = k - 1
            else:
                open_end = k
            if open_end > 0:
                open_x.append(self.features(z[:open_end], r[:open_end], lengths[:open_end], closed=False))
                open_y.extend([label] * open_end)
                open_w.extend([1.0 / open_end] * open_end)
        return (np.vstack(closed_x), np.array(closed_y), np.vstack(open_x), np.array(open_y), np.array(open_w))

    def fit(self, table: StreamTable, indexes: np.ndarray) -> "Stack":
        closed_x, closed_y, open_x, open_y, open_w = self.rows(table, indexes)
        self.closed_model = LogisticRegression(C=REGULARIZATION_C, max_iter=5000).fit(closed_x, closed_y)
        self.open_model = LogisticRegression(C=REGULARIZATION_C, max_iter=5000).fit(open_x, open_y, sample_weight=open_w)
        return self

    def stream_p(self, table: StreamTable, index: int) -> np.ndarray:
        z, r, lengths, closed = table.z[index], table.r[index], table.segment_length[index], table.closed[index]
        stack_logit = np.empty(len(z))
        if closed.any():
            stack_logit[closed] = self.closed_model.decision_function(self.features(z[closed], r[closed], lengths[closed], closed=True))
        if (~closed).any():
            stack_logit[~closed] = self.open_model.decision_function(self.features(z[~closed], r[~closed], lengths[~closed], closed=False))
        return 1.0 / (1.0 + np.exp(-stack_logit / TEMPERATURE))

    def weight_count(self) -> int:
        return int(self.closed_model.coef_.size + self.closed_model.intercept_.size
                   + self.open_model.coef_.size + self.open_model.intercept_.size)

    def describe(self) -> dict:
        return {
            "closed_coef": [float(value) for value in self.closed_model.coef_[0]],
            "closed_intercept": float(self.closed_model.intercept_[0]),
            "open_coef": [float(value) for value in self.open_model.coef_[0]],
            "open_intercept": float(self.open_model.intercept_[0]),
        }


def load_bases(split: str, bases: list[str]):
    cases = benchmark.load_cases(split)
    halves, metas = {}, {}
    for base in bases:
        predictions, meta = score.load_predictions(base, split, cases)
        halves[base] = score.Half(cases, predictions)
        metas[base] = meta
    return cases, halves, metas


def write_files(name: str, split: str, cases: list[dict], values: dict, size: int, us_per_call: float, extra: dict) -> None:
    benchmark.PREDICTIONS_DIR.mkdir(exist_ok=True)
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.tsv"
    partial = path.with_suffix(".tsv.partial")
    calls = 0
    with partial.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            stream_values = values[case["id"]]
            if len(stream_values) != len(case["stream"]):
                raise SystemExit(f"{name} {case['id']}: {len(stream_values)} values for {len(case['stream'])} prefixes")
            for k, value in enumerate(stream_values, start=1):
                probability = float(value)
                if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
                    raise SystemExit(f"{name} {case['id']} k={k}: p={value!r} is not a number from 0 to 1")
                output.write(f"{case['id']}\t{k}\t{probability!r}\n")
                calls += 1
    os.replace(partial, path)
    meta = {"name": name, "split": split, "detector": f"detectors.ensemble:{name}", "written_by": "detectors/ensemble.py",
            "size_bytes": int(size), "calls": calls, "us_per_call": us_per_call}
    meta.update(extra)
    (benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.name}: {len(cases)} streams, {calls} calls")


def timed_stream_p(stack: Stack, table: StreamTable, indexes) -> tuple[dict, float]:
    """p for every prefix of the given streams, and the stack's own mean time per prefix in us."""
    values, nanoseconds, prefixes = {}, 0, 0
    for index in indexes:
        start = time.perf_counter_ns()
        values[table.cases[index]["id"]] = stack.stream_p(table, index)
        nanoseconds += time.perf_counter_ns() - start
        prefixes += len(table.cases[index]["stream"])
    return values, nanoseconds / prefixes / 1000.0


def run_variant(name: str, split: str) -> None:
    variant = VARIANTS[name]
    bases = variant["bases"]
    dev_cases, dev_halves, dev_metas = load_bases("dev", bases)
    dev_table = StreamTable(dev_cases, dev_halves, bases)
    folds = np.array([fold_of(case["source"]) for case in dev_cases])

    dev_values, fold_weights, stack_us = {}, [], []
    for fold in range(FOLDS):
        stack = Stack(variant).fit(dev_table, np.flatnonzero(folds != fold))
        fold_weights.append(stack.describe())
        values, us = timed_stream_p(stack, dev_table, np.flatnonzero(folds == fold))
        dev_values.update(values)
        stack_us.append(us)
    full = Stack(variant).fit(dev_table, np.arange(len(dev_cases)))
    size = sum(dev_metas[base]["size_bytes"] for base in bases) + 4 * full.weight_count()
    common_meta = {"bases": bases, "sticky": variant["sticky"], "length_bins": variant["length"],
                   "stack_weights": full.weight_count(), "full_stack": full.describe(), "temperature": TEMPERATURE,
                   "regularization_C": REGULARIZATION_C}
    dev_us = sum(dev_metas[base]["us_per_call"] for base in bases) + float(np.mean(stack_us))
    write_files(name, "dev", dev_cases, dev_values, size, dev_us, dict(common_meta, **{
        "dev_scores": f"out-of-fold: {FOLDS} folds by crc32(source) % {FOLDS}; each dev stream is scored by the stack fitted on the other folds",
        "fold_stacks": fold_weights,
        "us_per_call_parts": {base: dev_metas[base]["us_per_call"] for base in bases} | {"stack": float(np.mean(stack_us))}}))
    print(f"{name}: full stack {full.describe()}")

    if split == "both":
        test_cases, test_halves, test_metas = load_bases("test", bases)
        test_table = StreamTable(test_cases, test_halves, bases)
        test_values, us = timed_stream_p(full, test_table, range(len(test_cases)))
        test_us = sum(test_metas[base]["us_per_call"] for base in bases) + us
        write_files(name, "test", test_cases, test_values, size, test_us, dict(common_meta, **{
            "test_scores": "one stack fitted on all of dev, applied to the base test files",
            "us_per_call_parts": {base: test_metas[base]["us_per_call"] for base in bases} | {"stack": us}}))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", required=True, choices=["dev", "both"])
    parser.add_argument("names", nargs="*", help="variant names; all variants when none is named")
    arguments = parser.parse_args()
    names = arguments.names or list(VARIANTS)
    for name in names:
        if name not in VARIANTS:
            raise SystemExit(f"unknown variant {name!r}; known: {', '.join(VARIANTS)}")
    for name in names:
        run_variant(name, arguments.split)


if __name__ == "__main__":
    main()
