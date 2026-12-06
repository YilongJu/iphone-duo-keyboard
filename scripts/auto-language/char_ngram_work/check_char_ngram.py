"""Checks of detectors/char_ngram.py on small real data from the dev half.

1. After training (both smoothing kinds) and after pruning, P(w | h) sums to 1 over the 28 symbols
   for sampled contexts, seen and unseen.
2. The float32 file and the 8-bit file decode to tables with the same n-grams; the float32 values
   match the trained values to float32 precision; each 8-bit value is the nearest codebook value.
3. The incremental score of a prefix equals the score computed from scratch.

Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/char_ngram_work/check_char_ngram.py
"""
import math
import random
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import benchmark
from detectors import char_ngram as cn

failures = 0


def check(condition: bool, message: str) -> None:
    global failures
    print(("PASS " if condition else "FAIL ") + message)
    if not condition:
        failures += 1


def distribution_sum(model, context: str) -> float:
    return sum(math.exp(model.logp(context, symbol)) for symbol in cn.ALPHABET)


def main():
    cases = benchmark.load_cases("dev")
    rng = random.Random(7)
    pinyin = [case["stream"] for case in cases if case["language"] == "zh"][:1500]
    texts = [cn.BOS + text for text in pinyin]
    contexts = [cn.BOS + text[1:][:rng.randint(0, 6)] for text in rng.sample(texts, 200)]
    contexts += ["".join(rng.choice(cn.ALPHABET) for _ in range(rng.randint(1, 5))) for _ in range(200)]
    for order in (3, 5):
        raw = cn.count_raw(texts, order)
        for smoothing in ("kn", "wb"):
            model = cn.train(raw, order, smoothing)
            worst = max(abs(distribution_sum(model, context) - 1.0) for context in contexts)
            check(worst < 1e-9, f"order {order} {smoothing}: trained distributions sum to 1 (worst error {worst:.2e})")
            before = len(model.prob)
            cn.prune(model, raw, 1e-6)
            worst = max(abs(distribution_sum(model, context) - 1.0) for context in contexts)
            check(len(model.prob) < before, f"order {order} {smoothing}: pruning removed {before - len(model.prob)} of {before} n-grams")
            check(worst < 1e-9, f"order {order} {smoothing}: pruned distributions sum to 1 (worst error {worst:.2e})")

            decoded, blob = cn.quantised_copy(model, None)
            same_keys = set(decoded.prob) == set(model.prob)
            check(same_keys, f"order {order} {smoothing}: float32 file keeps the same {len(model.prob)} n-grams")
            error = max(abs(decoded.prob[gram] - model.prob[gram]) for gram in model.prob)
            bow_error = max(abs(decoded.bow.get(context, 0.0) - value) for context, value in model.bow.items())
            check(error < 1e-5 and bow_error < 1e-5, f"order {order} {smoothing}: float32 values match (worst {max(error, bow_error):.1e})")

            decoded8, blob8 = cn.quantised_copy(model, 8)
            check(set(decoded8.prob) == set(model.prob), f"order {order} {smoothing}: 8-bit file keeps the same n-grams")
            check(len(blob8) < len(blob), f"order {order} {smoothing}: 8-bit file {len(blob8)} bytes < float32 file {len(blob)} bytes")
            per_order_ok = True
            for j in range(1, order + 1):
                values = np.array([model.prob[gram] for gram in model.prob if len(gram) == j])
                codes = np.unique([decoded8.prob[gram] for gram in model.prob if len(gram) == j])
                nearest = codes[np.abs(values[:, None] - codes[None, :]).argmin(axis=1)]
                got = np.array([decoded8.prob[gram] for gram in model.prob if len(gram) == j])
                per_order_ok &= bool(np.all(np.abs(got - nearest) < 1e-6)) and codes.size <= 256
            check(per_order_ok, f"order {order} {smoothing}: each 8-bit value is the nearest of at most 256 codes")
            worst8 = max(abs(distribution_sum(decoded8, context) - 1.0) for context in contexts)
            print(f"     8-bit distributions sum to 1 within {worst8:.3f} (quantisation does not renormalise)")

    detector = cn.CharNgram(order=4, prune_threshold=1e-7)
    detector.fit(cases[:4000] + [case for case in cases if case["language"] == "zh"][:1500])
    streams = [case["stream"] for case in rng.sample(cases, 300)]
    mismatches = 0
    for stream in streams:
        incremental = [detector.p_chinese(stream[:k]) for k in range(1, len(stream) + 1)]
        for k in range(1, len(stream) + 1):
            detector._last = None
            if detector.p_chinese(stream[:k]) != incremental[k - 1]:
                mismatches += 1
        detector._last = None
    check(mismatches == 0, f"incremental scores equal scores from scratch on 300 streams ({mismatches} differ)")
    check(detector.size_bytes() == sum(len(blob) for blob in detector.blobs) + 8, f"size_bytes {detector.size_bytes()} is the file length")
    print(f"\n{failures} failures")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
