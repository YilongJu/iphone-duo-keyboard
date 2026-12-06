"""Checks of the context study's parts. Reads the dev half only.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/check_study.py
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import benchmark  # noqa: E402
import score  # noqa: E402
import study  # noqa: E402
from load import load_half  # noqa: E402

failures = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{('  ' + detail) if detail else ''}")
    if not ok:
        failures.append(name)


def main() -> None:
    method = "char_ngram_n4_aug"
    dev = load_half(method, "dev")

    # 1. The loader's first-space p gives the scorer's own 1% first-space threshold.
    stored = json.loads((benchmark.RESULTS_DIR / f"{method}.json").read_text(encoding="utf-8"))
    expected = stored["thresholds"]["first_space"]["1%"]
    mine = score.threshold_for(dev["p_first"][~dev["is_zh"]], 0.01)
    check("loader matches the scorer's first-space threshold", mine == expected, f"{mine} vs {expected}")
    expected_second = stored["thresholds"]["second_space"]["1%"]
    mine_second = score.threshold_for(dev["p_second"][~dev["is_zh"]], 0.01)
    check("loader matches the scorer's second-space threshold", mine_second == expected_second, f"{mine_second} vs {expected_second}")

    # 2. The Platt fit sets the log-likelihood gradient to zero.
    x = study.logit(dev["p_first"])
    y = dev["is_zh"].astype(float)
    slope, intercept = study.platt_fit(x, y)
    mu = study.sigmoid(slope * x + intercept)
    gradient = np.array([np.sum((y - mu) * x), np.sum(y - mu)])
    check("Platt gradient is zero at the fit", np.max(np.abs(gradient)) < 1e-6, f"gradient {gradient}")

    # 3. Chains: the switch share matches s, and each sentence holds a stream of its language.
    for s in (0.05, 0.20):
        index, language = study.make_chains(dev["is_zh"], s, 1)
        observed = float(np.mean(language[:, 1:] != language[:, :-1]))
        check(f"chain switch share near s={s}", abs(observed - s) < 0.005, f"{observed:.4f}")
        check(f"chain streams match their language at s={s}", bool(np.array_equal(dev["is_zh"][index], language)))
    index_a, _ = study.make_chains(dev["is_zh"], 0.05, 7)
    index_b, _ = study.make_chains(dev["is_zh"], 0.05, 7)
    check("same seed gives the same chains", bool(np.array_equal(index_a, index_b)))

    # 4. With b = 0 the previous-language source changes no decision.
    z = slope * x + intercept
    index, language = study.make_chains(dev["is_zh"], 0.10, 3)
    same = np.array_equal(study.decide(z, index, language, 0.0, 0.0, "true"), study.decide(z, index, language, 0.0, 0.0, "own"))
    check("b = 0 makes both sources equal", bool(same))

    # 5. The bisection threshold meets the target, and a slightly lower one misses the target.
    threshold = study.threshold_on_chains(z, index, language, 2.0, "own")
    at = study.english_rate(study.decide(z, index, language, 2.0, threshold, "own"), language)
    below = study.english_rate(study.decide(z, index, language, 2.0, threshold - 1e-6, "own"), language)
    check("bisection threshold meets 1%", at <= 0.01 < below, f"at {at:.5f}, just below {below:.5f}")

    # 6. Override scopes on one hand-built chain: 5 English sentences, then 15 Chinese ones.
    #    The detector is right on every sentence except sentence 0, which it calls Chinese.
    language = np.array([[False] * 5 + [True] * 15])
    z_hand = np.where(language[0], 5.0, -5.0)
    z_hand[0] = 5.0
    index = np.arange(20)[None, :]
    expected_taps = {"sentence": (1, 0), "field": (1, 1), "timer_3": (1, 0), "timer_5": (1, 1)}
    for scope, (auto, lock) in expected_taps.items():
        m = study.simulate_override(z_hand, index, language, 0.0, 0.0, scope)
        got = (round(m["auto_error_taps_per_100"] * 20 / 100), round(m["lock_error_taps_per_100"] * 20 / 100))
        check(f"override taps, scope {scope}", got == (auto, lock), f"got {got}, expected {(auto, lock)}")

    # 7. Runs of wrong sentences.
    wrong = np.array([[True, True, False, True, True, True] + [False] * 14])
    runs = sorted(study.error_runs(wrong).tolist())
    check("error runs", runs == [2, 3], f"{runs}")
    check("run of 3 found", bool(study._run_at_least(wrong, 3).any()) and not bool(study._run_at_least(wrong[:, :3], 3).any()))

    # 8. The offer thresholds keep wrong offers at most 1% on dev, per direction.
    decided = dev["p_first"] >= mine
    offer = study.offer_thresholds(dev["p_second"], decided, dev["is_zh"], dev["has_second_space"])
    right_en = ~decided & ~dev["is_zh"] & dev["has_second_space"]
    right_zh = decided & dev["is_zh"] & dev["has_second_space"]
    share_zh = float(np.mean(dev["p_second"][right_en] >= offer["offer_chinese_when_p_at_least"]))
    share_en = float(np.mean(dev["p_second"][right_zh] <= offer["offer_english_when_p_at_most"]))
    check("wrong offers at most 1% per direction on dev", share_zh <= 0.01 and share_en <= 0.01, f"{share_zh:.4f}, {share_en:.4f}")

    if failures:
        raise SystemExit(f"{len(failures)} check(s) failed: {failures}")
    print("all checks passed")


if __name__ == "__main__":
    main()
