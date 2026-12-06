"""Context study for the auto language benchmark.

Questions:
 1. A prior from the language of the previous sentence, added to calibrated log odds.
 2. Where the previous language comes from: the true language, or the keyboard's own decision.
 3. Manual override scopes and their tap cost.
 4. A one-tap conversion offer after the second space.

Every threshold and the calibration come from the dev half. The test half is read only with
--split both, after the settings are fixed.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/study.py --split dev
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/study.py --split both
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import score  # noqa: E402  (threshold_for: the scorer's threshold rule)
from load import load_half  # noqa: E402

METHODS = ["char_ngram_n4_aug", "ensemble_top3", "lexicon_bayes"]
SWITCH_RATES = [0.02, 0.05, 0.10, 0.20]
ASSUMED_SWITCH_RATES = [0.05, 0.10, 0.20]
CAPS = [1.0, 2.0, 3.0, 4.0]
SOURCES = ["true", "own"]
CHAIN_LENGTH = 20
CHAINS = 10_000
SEED_BASE = 20261205
TARGET = 0.01
CLEAR_LOG_ODDS = 4.0
OVERRIDE_SWITCH_RATES = [0.05, 0.10]
OVERRIDE_SCOPES = ["sentence", "field", "timer_3", "timer_5"]
OFFER_TARGET = 0.01
# The switch rate whose dev chains set the single threshold of the one-threshold check.
FIXED_THRESHOLD_S = 0.05


# ---- Calibration ----

def logit(p: np.ndarray) -> np.ndarray:
    if np.any(p <= 0.0) or np.any(p >= 1.0):
        raise SystemExit("p of exactly 0 or 1 has no log odds; the calibration needs p strictly inside 0 to 1")
    return np.log(p) - np.log1p(-p)


def sigmoid(eta: np.ndarray) -> np.ndarray:
    return 0.5 * (1.0 + np.tanh(0.5 * eta))


def platt_fit(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Logistic fit of y on x by Newton steps. Returns slope and intercept."""
    design = np.column_stack((x, np.ones_like(x)))
    weights = np.array([1.0, 0.0])
    for _ in range(200):
        mu = sigmoid(design @ weights)
        gradient = design.T @ (y - mu)
        hessian = (design * (mu * (1.0 - mu))[:, None]).T @ design
        step = np.linalg.solve(hessian, gradient)
        weights = weights + step
        if np.max(np.abs(step)) < 1e-10:
            return float(weights[0]), float(weights[1])
    raise SystemExit(f"Platt fit did not converge after 200 Newton steps (last step {step})")


# ---- Chains ----

def chain_seed(split: str, s: float) -> int:
    return SEED_BASE + (0 if split == "dev" else 500_000) + int(round(s * 1000))


def make_chains(is_zh: np.ndarray, s: float, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Case indices and true languages (True = Chinese) of CHAINS chains of CHAIN_LENGTH sentences."""
    rng = np.random.default_rng(seed)
    language = np.empty((CHAINS, CHAIN_LENGTH), dtype=bool)
    language[:, 0] = rng.random(CHAINS) < 0.5
    switches = rng.random((CHAINS, CHAIN_LENGTH - 1)) < s
    for j in range(1, CHAIN_LENGTH):
        language[:, j] = language[:, j - 1] ^ switches[:, j - 1]
    zh_pool, en_pool = np.flatnonzero(is_zh), np.flatnonzero(~is_zh)
    zh_pick = zh_pool[rng.integers(0, zh_pool.size, size=language.shape)]
    en_pick = en_pool[rng.integers(0, en_pool.size, size=language.shape)]
    index = np.where(language, zh_pick, en_pick)
    if not np.array_equal(is_zh[index], language):
        raise SystemExit("chain sampling put a stream of the wrong language in a chain")
    return index, language


# ---- The keyboard without overrides ----

def prior_from(previous_zh: np.ndarray, b: float) -> np.ndarray:
    return np.where(previous_zh, b, -b)


def decide(z: np.ndarray, index: np.ndarray, language: np.ndarray, b: float, threshold: float, source: str) -> np.ndarray:
    """First-space decisions (True = Chinese) for every chain sentence."""
    scores = z[index]
    if source == "true":
        prior = np.zeros_like(scores)
        prior[:, 1:] = prior_from(language[:, :-1], b)
        return scores + prior >= threshold
    decisions = np.empty_like(language)
    decisions[:, 0] = scores[:, 0] >= threshold
    for j in range(1, CHAIN_LENGTH):
        decisions[:, j] = scores[:, j] + prior_from(decisions[:, j - 1], b) >= threshold
    return decisions


def english_rate(decisions: np.ndarray, language: np.ndarray) -> float:
    return float(decisions[~language].mean())


def threshold_on_chains(z: np.ndarray, index: np.ndarray, language: np.ndarray, b: float, source: str) -> float:
    """The lowest threshold at which at most TARGET of the English chain sentences switch."""
    if source == "true":
        scores = z[index].copy()
        scores[:, 1:] += prior_from(language[:, :-1], b)
        return score.threshold_for(scores[~language], TARGET)
    # With the keyboard's own decisions, every decision can only fall as the threshold rises,
    # so the English false-switch rate falls with the threshold, and bisection finds the edge.
    low, high = float(z.min() - b - 1.0), float(z.max() + b + 1.0)
    if english_rate(decide(z, index, language, b, low, source), language) <= TARGET:
        raise SystemExit("bisection: the lowest threshold already meets the target")
    if english_rate(decide(z, index, language, b, high, source), language) > TARGET:
        raise SystemExit("bisection: the highest threshold misses the target")
    for _ in range(80):
        middle = 0.5 * (low + high)
        if english_rate(decide(z, index, language, b, middle, source), language) <= TARGET:
            high = middle
        else:
            low = middle
    return high


def error_runs(wrong: np.ndarray) -> np.ndarray:
    """Lengths of every run of consecutive wrong sentences inside a chain."""
    padded = np.concatenate((np.zeros((wrong.shape[0], 1), bool), wrong, np.zeros((wrong.shape[0], 1), bool)), axis=1)
    edges = np.diff(padded.astype(np.int8), axis=1)
    starts = np.argwhere(edges == 1)
    ends = np.argwhere(edges == -1)
    return ends[:, 1] - starts[:, 1]


def rate(values: np.ndarray, mask: np.ndarray) -> float | None:
    return float(values[mask].mean()) if mask.any() else None


def chain_measures(half: dict, z: np.ndarray, index: np.ndarray, language: np.ndarray, decisions: np.ndarray) -> dict:
    category = half["category"][index]
    wrong = decisions != language
    after_switch = np.zeros_like(language)
    after_switch[:, 1:] = language[:, 1:] != language[:, :-1]
    clear = np.abs(z[index]) > CLEAR_LOG_ODDS
    previous_wrong = np.zeros_like(wrong)
    previous_wrong[:, 1:] = wrong[:, :-1]
    later = np.zeros_like(wrong)
    later[:, 1:] = True
    runs = error_runs(wrong)
    return {
        "english_false_switch": rate(decisions, ~language),
        "english_pinyin_like_false_switch": rate(decisions, ~language & half["pinyin_like"][index]),
        "pinyin_recall": rate(decisions, language),
        "pinyin_recall_zh_initials": rate(decisions, category == "zh_initials"),
        "pinyin_recall_zh_word_commit": rate(decisions, category == "zh_word_commit"),
        "error_rate": float(wrong.mean()),
        "error_after_switch": rate(wrong, after_switch),
        "after_switch_sentences": int(after_switch.sum()),
        "clear_share": float(clear.mean()),
        "clear_error_rate": rate(wrong, clear),
        "clear_errors": int((wrong & clear).sum()),
        "error_given_previous_wrong": rate(wrong, later & previous_wrong),
        "error_given_previous_right": rate(wrong, later & ~previous_wrong),
        "mean_error_run": float(runs.mean()) if runs.size else None,
        "longest_error_run": int(runs.max()) if runs.size else 0,
        "chains_with_run_3_or_more": float(np.mean(np.any(_run_at_least(wrong, 3), axis=1))),
        "sentences": int(wrong.size),
    }


def _run_at_least(wrong: np.ndarray, length: int) -> np.ndarray:
    """True at position j when sentences j-length+1 to j are all wrong."""
    result = wrong[:, length - 1:].copy()
    for shift in range(1, length):
        result &= wrong[:, length - 1 - shift:wrong.shape[1] - shift]
    return result


# ---- Priors ----

def prior_configs() -> list[dict]:
    configs = [{"name": "cold", "s0": None, "cap": None, "b": 0.0}]
    for s0 in ASSUMED_SWITCH_RATES:
        for cap in CAPS:
            raw = math.log((1.0 - s0) / s0)
            configs.append({"name": f"s0={s0:.2f},cap={cap:g}", "s0": s0, "cap": cap, "b": min(raw, cap)})
    return configs


# ---- Overrides ----

def simulate_override(z: np.ndarray, index: np.ndarray, language: np.ndarray, b: float, threshold: float, scope: str) -> dict:
    """A user who taps the language key on every sentence the keyboard gets wrong.

    sentence: the tap fixes the sentence; auto resumes, with the fixed language as the previous one.
    field: the tap locks the tapped language for the rest of the chain (one chain is one field).
    timer_N: the tap locks the tapped language for the next N sentences.
    In every scope the previous language is the true one, because every wrong sentence is fixed.
    """
    scores = z[index]
    n = index.shape[0]
    lock_language = np.zeros(n, dtype=bool)
    lock_left = np.zeros(n, dtype=np.int64)
    timer = {"sentence": 0, "field": CHAIN_LENGTH + 1, "timer_3": 3, "timer_5": 5}[scope]
    auto_taps = np.zeros(n, dtype=np.int64)
    lock_taps = np.zeros(n, dtype=np.int64)
    for j in range(CHAIN_LENGTH):
        locked = lock_left > 0
        prior = np.zeros(n) if j == 0 else prior_from(language[:, j - 1], b)
        auto = scores[:, j] + prior >= threshold
        used = np.where(locked, lock_language, auto)
        wrong = used != language[:, j]
        auto_taps += wrong & ~locked
        lock_taps += wrong & locked
        lock_left = np.where(locked, lock_left - 1, lock_left)
        lock_language = np.where(wrong, language[:, j], lock_language)
        lock_left = np.where(wrong, timer, lock_left)
    sentences = index.size
    return {
        "taps_per_100": float(100.0 * (auto_taps.sum() + lock_taps.sum()) / sentences),
        "auto_error_taps_per_100": float(100.0 * auto_taps.sum() / sentences),
        "lock_error_taps_per_100": float(100.0 * lock_taps.sum() / sentences),
        "wrong_and_not_fixed_per_100": 0.0,
    }


# ---- Second-space offer ----

def offer_thresholds(p_second: np.ndarray, decided_zh: np.ndarray, truth_zh: np.ndarray, second: np.ndarray) -> dict:
    """Thresholds on the second-space p, set so that at most OFFER_TARGET of the correctly decided
    sentences with a second space get an offer, per direction."""
    right_en = ~decided_zh & ~truth_zh & second
    right_zh = decided_zh & truth_zh & second
    to_zh = score.threshold_for(p_second[right_en], OFFER_TARGET)
    # Offer English when p_second <= to_en: mirror the rule on -p.
    to_en = -score.threshold_for(-p_second[right_zh], OFFER_TARGET)
    return {"offer_chinese_when_p_at_least": to_zh, "offer_english_when_p_at_most": to_en}


def offer_measures(p_second, decided_zh, truth_zh, second, thresholds) -> dict:
    offer_zh = ~decided_zh & second & (p_second >= thresholds["offer_chinese_when_p_at_least"])
    offer_en = decided_zh & second & (p_second <= thresholds["offer_english_when_p_at_most"])
    result = {}
    for name, wrong_mask, offer in (
            ("english_decided_as_chinese", decided_zh & ~truth_zh, offer_en),
            ("chinese_decided_as_english", ~decided_zh & truth_zh, offer_zh)):
        result[name] = {
            "errors": int(wrong_mask.sum()),
            "errors_with_second_space": int((wrong_mask & second).sum()),
            "caught": int((wrong_mask & offer).sum()),
            "caught_share": rate(offer, wrong_mask),
            "caught_share_of_errors_with_second_space": rate(offer, wrong_mask & second),
        }
    right = decided_zh == truth_zh
    any_offer = offer_zh | offer_en
    result["wrong_offers_among_right_with_second_space"] = rate(any_offer, right & second)
    result["wrong_offers_among_right"] = rate(any_offer, right)
    errors = decided_zh != truth_zh
    result["all_errors"] = int(errors.sum())
    result["all_caught"] = int((errors & any_offer).sum())
    result["all_caught_share"] = rate(any_offer, errors)
    return result


# ---- Main ----

def run(split_mode: str, explore: bool) -> dict:
    splits = ["dev"] if split_mode == "dev" else ["dev", "test"]
    results = {"settings": {
        "methods": METHODS, "switch_rates": SWITCH_RATES, "assumed_switch_rates": ASSUMED_SWITCH_RATES,
        "caps": CAPS, "chain_length": CHAIN_LENGTH, "chains_per_half_and_switch_rate": CHAINS,
        "seeds": {split: {f"{s:.2f}": chain_seed(split, s) for s in SWITCH_RATES} for split in splits},
        "english_false_switch_target": TARGET, "clear_log_odds": CLEAR_LOG_ODDS, "offer_target": OFFER_TARGET,
        "splits": splits}, "methods": {}}
    configs = prior_configs()
    for method in METHODS:
        halves = {split: load_half(method, split) for split in splits}
        dev = halves["dev"]
        slope, intercept = platt_fit(logit(dev["p_first"]), dev["is_zh"].astype(float))
        z = {split: slope * logit(h["p_first"]) + intercept for split, h in halves.items()}
        entry = {"calibration": {"slope": slope, "intercept": intercept}, "chains": {}, "override": {}, "offer": {}}

        # Questions 1 and 2.
        chains = {split: {s: make_chains(halves[split]["is_zh"], s, chain_seed(split, s)) for s in SWITCH_RATES} for split in splits}
        thresholds = {}
        for s in SWITCH_RATES:
            key_s = f"{s:.2f}"
            entry["chains"][key_s] = {}
            for config in configs:
                for source in SOURCES:
                    if config["name"] == "cold" and source == "own":
                        continue
                    index, language = chains["dev"][s]
                    threshold = threshold_on_chains(z["dev"], index, language, config["b"], source)
                    thresholds[(s, config["name"], source)] = threshold
                    row = {"b": config["b"], "threshold": threshold}
                    for split in splits:
                        index, language = chains[split][s]
                        decisions = decide(z[split], index, language, config["b"], threshold, source)
                        row[split] = chain_measures(halves[split], z[split], index, language, decisions)
                    entry["chains"][key_s][f"{config['name']}|{source}"] = row
            print(f"{method} s={s:.2f}: done", flush=True)
        if explore:
            results["methods"][method] = entry
            continue

        # Recommended prior: the lowest dev share of wrong sentences (both languages), averaged over
        # every switch rate, with the keyboard's own decisions as the previous language. A tie goes
        # to the smaller b, then to the smaller cap.
        best = None
        for config in configs[1:]:
            error = float(np.mean([entry["chains"][f"{s:.2f}"][f"{config['name']}|own"]["dev"]["error_rate"] for s in SWITCH_RATES]))
            rank = (round(error, 12), config["b"], config["cap"])
            if best is None or rank < best[0]:
                best = (rank, config)
        recommended = best[1]
        entry["recommended_prior"] = {"name": recommended["name"], "s0": recommended["s0"], "cap": recommended["cap"], "b": recommended["b"],
                                      "dev_mean_error_rate_own": best[0][0],
                                      "dev_mean_error_rate_cold": float(np.mean([entry["chains"][f"{s:.2f}"]["cold|true"]["dev"]["error_rate"] for s in SWITCH_RATES]))}

        # One threshold for every switch rate: set on the dev chains with s = FIXED_THRESHOLD_S,
        # then applied to the chains of every switch rate.
        entry["one_threshold"] = {}
        for config in (configs[0], recommended):
            for source in SOURCES:
                if config["name"] == "cold" and source == "own":
                    continue
                threshold = thresholds[(FIXED_THRESHOLD_S, config["name"], source)]
                row = {"threshold": threshold, "set_at_s": FIXED_THRESHOLD_S}
                for s in SWITCH_RATES:
                    row[f"{s:.2f}"] = {}
                    for split in splits:
                        index, language = chains[split][s]
                        decisions = decide(z[split], index, language, config["b"], threshold, source)
                        m = chain_measures(halves[split], z[split], index, language, decisions)
                        row[f"{s:.2f}"][split] = {key: m[key] for key in ("english_false_switch", "pinyin_recall", "error_rate", "error_after_switch")}
                entry["one_threshold"][f"{config['name']}|{source}"] = row

        # Question 3.
        for s in OVERRIDE_SWITCH_RATES:
            key_s = f"{s:.2f}"
            entry["override"][key_s] = {}
            for config in (configs[0], recommended):
                threshold = thresholds[(s, config["name"], "true")]
                for scope in OVERRIDE_SCOPES:
                    row = {"prior": config["name"], "threshold": threshold}
                    for split in splits:
                        index, language = chains[split][s]
                        row[split] = simulate_override(z[split], index, language, config["b"], threshold, scope)
                    entry["override"][key_s][f"{config['name']}|{scope}"] = row

        # Question 4, cold, stream level, at the scorer's 1% first-space threshold.
        first_threshold = score.threshold_for(dev["p_first"][~dev["is_zh"]], TARGET)
        decided = {split: h["p_first"] >= first_threshold for split, h in halves.items()}
        offer = offer_thresholds(dev["p_second"], decided["dev"], dev["is_zh"], dev["has_second_space"])
        entry["offer"]["cold_streams"] = {"first_space_threshold_p": first_threshold, "thresholds": offer}
        for split, h in halves.items():
            entry["offer"]["cold_streams"][split] = offer_measures(h["p_second"], decided[split], h["is_zh"], h["has_second_space"], offer)
        # Question 4 with the recommended prior on chains, true previous language, s = 0.05 and 0.10.
        for s in OVERRIDE_SWITCH_RATES:
            threshold = thresholds[(s, recommended["name"], "true")]
            flat = {}
            for split in splits:
                index, language = chains[split][s]
                decisions = decide(z[split], index, language, recommended["b"], threshold, "true")
                h = halves[split]
                flat[split] = (h["p_second"][index].ravel(), decisions.ravel(), language.ravel(), h["has_second_space"][index].ravel())
            chain_offer = offer_thresholds(*flat["dev"])
            row = {"prior": recommended["name"], "thresholds": chain_offer}
            for split in splits:
                row[split] = offer_measures(*flat[split], chain_offer)
            entry["offer"][f"prior_chains_s={s:.2f}"] = row
        results["methods"][method] = entry
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--split", required=True, choices=["dev", "both"])
    parser.add_argument("--explore", action="store_true", help="questions 1 and 2 only, on dev, without the selection")
    arguments = parser.parse_args()
    if arguments.explore and arguments.split != "dev":
        raise SystemExit("--explore runs on the dev half only")
    results = run(arguments.split, arguments.explore)
    path = HERE / ("results.json" if arguments.split == "both" else "results.dev.json")
    path.write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
