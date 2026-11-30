"""Paired bootstrap of the test top-1 difference between a fine-tuned model and its base model.

Each model uses its own dev-tuned setting (w, m), read from build/zh-lm/bench/results/NAME.json
(written by scripts/zh-lm/bench/evaluate.py). The script rebuilds the choices of both models on the
same test cases with evaluate.py's own Cases class, and takes the per-case difference
right(FT) - right(BASE). The 95% interval comes from 2,000 resamples of twin groups (the clean case
and its slip and fuzzy_sound twins form one group), seed 20261128.

Twin groups. The list rows have no "twin" field, so evaluate.group_of gives each case its own group
and evaluate.py resamples single cases. This script takes the twin group from the case id instead:
the id without its final "-CATEGORY" part. It checks that every id ends with its category and that
all cases of one group share one context and one intended text. The script also gives the gain of
each model over the engine with twin-group intervals, beside the per-case intervals of evaluate.py.

Usage, in WSL with the converter environment:
    taskset -c 0-15 nice -n 10 /root/venvs/zh-lm-convert/bin/python -I paired_bootstrap.py FT BASE
Output: build/zh-lm/bench/results/FT.vs_base.json
"""
import json
import sys
from pathlib import Path

BENCH_SCRIPTS = Path(__file__).resolve().parents[1] / "bench"
sys.path.insert(0, str(BENCH_SCRIPTS))
import numpy as np  # noqa: E402

import evaluate  # noqa: E402
from bench_common import BENCH  # noqa: E402

SETS = {"zh-context.test": ["zh-context.test"], "tatoeba.test": ["tatoeba.test"],
        "test union": ["zh-context.test", "tatoeba.test"]}


def setting_of(name: str) -> tuple[float, float]:
    result = json.loads((BENCH / "results" / f"{name}.json").read_text(encoding="utf-8"))
    return result["setting"]["w"], result["setting"]["m"]


def twin_groups(cases: list[dict]) -> list[str]:
    groups, seen = [], {}
    for case in cases:
        suffix = "-" + case["category"]
        if not case["id"].endswith(suffix):
            raise SystemExit(f"{case['id']} does not end with its category {case['category']}")
        group = case["id"][:-len(suffix)]
        key = (case["context"], case["intended"])
        if seen.setdefault(group, key) != key:
            raise SystemExit(f"the twin group {group} holds cases with different contexts or intended texts")
        groups.append(group)
    return groups


def compare(ft: str, base: str, sets: list[str], rng: np.random.Generator) -> dict:
    ft_cases = evaluate.Cases(ft, sets)
    base_cases = evaluate.Cases(base, sets)
    ft_ids = [case["id"] for case in ft_cases.cases]
    if ft_ids != [case["id"] for case in base_cases.cases]:
        raise SystemExit("the two models do not have the same cases in the same order")
    ft_right = ft_cases.right(ft_cases.choose(*setting_of(ft)))
    base_right = base_cases.right(base_cases.choose(*setting_of(base)))
    difference = ft_right.astype(float) - base_right.astype(float)
    groups = twin_groups(ft_cases.cases)
    low, high = evaluate.bootstrap_gain(difference, groups, rng)
    engine_right = ft_cases.right(np.zeros(len(ft_ids), dtype=int))
    gains = {}
    for label, right in (("ft", ft_right), ("base", base_right)):
        gain = right.astype(float) - engine_right.astype(float)
        gains[label] = {"gain": float(gain.mean()), "gain_95_twin_groups": evaluate.bootstrap_gain(gain, groups, rng)}
    return {
        "cases": len(ft_ids), "twin_groups": len(set(groups)),
        "top1_ft": float(ft_right.mean()), "top1_base": float(base_right.mean()),
        "difference": float(difference.mean()), "difference_95": [low, high],
        "ft_right_base_wrong": int((ft_right & ~base_right).sum()),
        "ft_wrong_base_right": int((~ft_right & base_right).sum()),
        "engine_top1": float(engine_right.mean()), "gain_over_engine": gains,
    }


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: paired_bootstrap.py FT BASE")
    ft, base = sys.argv[1:]
    rng = np.random.default_rng(evaluate.SEED)
    result = {
        "ft": ft, "base": base,
        "setting_ft": dict(zip(("w", "m"), setting_of(ft))), "setting_base": dict(zip(("w", "m"), setting_of(base))),
        "method": ("per-case right(ft) - right(base) on the same test cases, each model at its own dev-tuned (w, m); "
                   f"paired bootstrap of twin groups, {evaluate.RESAMPLES} resamples, seed {evaluate.SEED}, "
                   "2.5 and 97.5 percentiles"),
        "sets": {label: compare(ft, base, sets, rng) for label, sets in SETS.items()},
    }
    out = BENCH / "results" / f"{ft}.vs_base.json"
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
