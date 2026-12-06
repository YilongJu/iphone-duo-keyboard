"""Checks the ensemble prediction files against the formula in detectors/ensemble.py.

The check does not import detectors/ensemble.py. For a fixed sample of streams, it recomputes every
p from the base prediction files and the stack weights stored in the meta file:
    z_m = logit(p_m), r_m = running highest z_m, closed = the prefix ends with a space,
    stack logit = w . features + b, p = sigmoid(stack logit / temperature)
Dev streams use the weights of their own fold (crc32(source) % 5). Test streams use the full stack.
The negative control scores the same dev streams with the next fold's weights, which must differ.
The script also checks that no two different first segments share a value among the 100 highest
English first-space scores on dev, and that no p equals 1.0. Equal prefixes in one fold share a
value by design.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/check_ensemble.py <variant> [<variant> ...]
"""
import json
import sys
import zlib

import numpy as np

import common
from common import benchmark, score

SAMPLE = 400
SEED = 7
LENGTH_EDGES = (3, 5, 8)
FOLDS = 5


def features(z, r, length, closed, sticky, length_bins):
    x = np.concatenate([z, r]) if sticky else z.copy()
    if closed and length_bins:
        b = sum(length >= edge for edge in LENGTH_EDGES)
        parts = [x if index == b else np.zeros_like(x) for index in range(len(LENGTH_EDGES) + 1)]
        intercepts = np.array([1.0 if index == b else 0.0 for index in range(1, len(LENGTH_EDGES) + 1)])
        x = np.concatenate(parts + [intercepts])
    return x


def stream_p(stream, base_values, weights, meta):
    z_all = np.column_stack([common.logit(values) for values in base_values])
    r_all = np.maximum.accumulate(z_all, axis=0)
    out = []
    for k in range(1, len(stream) + 1):
        closed = stream[k - 1] == " "
        length = len(benchmark.current_segment(stream[:k]))
        x = features(z_all[k - 1], r_all[k - 1], length, closed, meta["sticky"], meta["length_bins"])
        side = "closed" if closed else "open"
        stack_logit = float(np.dot(weights[f"{side}_coef"], x) + weights[f"{side}_intercept"])
        out.append(1.0 / (1.0 + np.exp(-stack_logit / meta["temperature"])))
    return np.array(out)


def check_split(name, split, rng, failures):
    meta = json.loads((benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json").read_text(encoding="utf-8"))
    cases = benchmark.load_cases(split)
    own, _ = score.load_predictions(name, split, cases)
    bases = {base: score.load_predictions(base, split, cases)[0] for base in meta["bases"]}
    sample = rng.choice(len(cases), SAMPLE, replace=False)
    worst, worst_control, control_differs = 0.0, None, 0
    for index in sample:
        case = cases[index]
        base_values = [bases[base][case["id"]] for base in meta["bases"]]
        if split == "dev":
            fold = zlib.crc32(case["source"].encode("utf-8")) % FOLDS
            weights = meta["fold_stacks"][fold]
            control = stream_p(case["stream"], base_values, meta["fold_stacks"][(fold + 1) % FOLDS], meta)
            difference = np.max(np.abs(control - own[case["id"]]))
            worst_control = difference if worst_control is None else min(worst_control, difference)
            control_differs += difference > 1e-9
        else:
            weights = meta["full_stack"]
        expected = stream_p(case["stream"], base_values, weights, meta)
        worst = max(worst, float(np.max(np.abs(expected - own[case["id"]]))))
    ok = worst < 1e-12
    print(f"{name} {split}: largest |p - recomputed p| over {SAMPLE} streams = {worst:.3e} -> {'pass' if ok else 'FAIL'}")
    if not ok:
        failures.append(f"{name} {split} recompute")
    if split == "dev":
        control_ok = control_differs == SAMPLE
        print(f"   negative control (next fold's weights): {control_differs} of {SAMPLE} streams differ by more than 1e-9 "
              f"-> {'pass' if control_ok else 'FAIL'}")
        if not control_ok:
            failures.append(f"{name} dev negative control")
        half = score.Half(cases, own)
        english_rows = np.flatnonzero(~half.is_chinese)
        top = english_rows[np.argsort(-half.scores["first_space"][english_rows], kind="mergesort")[:100]]
        segments_by_value = {}
        for row in top:
            segments_by_value.setdefault(float(half.scores["first_space"][row]), set()).add(cases[row]["first_segment"])
        ties = sum(1 for segments in segments_by_value.values() if len(segments) > 1)
        highest = max(float(np.max(values)) for values in own.values())
        print(f"   among the 100 highest English first-space scores, values shared by different first segments: {ties}; "
              f"highest p in the file {highest!r} -> {'pass' if ties == 0 and highest < 1.0 else 'FAIL'}")
        if ties or highest >= 1.0:
            failures.append(f"{name} ties")


def main():
    names = sys.argv[1:]
    if not names:
        raise SystemExit(__doc__)
    failures = []
    for name in names:
        for split in ("dev", "test"):
            if (benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json").exists():
                check_split(name, split, np.random.default_rng(SEED), failures)
    if failures:
        raise SystemExit("FAILED: " + ", ".join(failures))
    print("all checks pass")


if __name__ == "__main__":
    main()
