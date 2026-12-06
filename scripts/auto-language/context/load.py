"""Loads the first-space and second-space p of a method for one half, one row per case.

The context study reads only these two positions, so the loader keeps only them.
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import benchmark  # noqa: E402


def has_second_space(stream: str) -> bool:
    """True when the stream holds a second typed space."""
    return stream.count(" ") >= 2


def load_half(method: str, split: str) -> dict:
    """Arrays for one half: language, category, flags, p at the first and second space."""
    cases = benchmark.load_cases(split)
    index = {case["id"]: number for number, case in enumerate(cases)}
    first_k = np.array([benchmark.first_space_k(case["stream"]) for case in cases])
    second_k = np.array([benchmark.second_space_k(case["stream"]) for case in cases])
    p_first = np.full(len(cases), np.nan)
    p_second = np.full(len(cases), np.nan)
    path = benchmark.PREDICTIONS_DIR / f"{method}.{split}.tsv"
    if not path.exists():
        raise SystemExit(f"{path} is missing")
    with path.open(encoding="utf-8") as rows:
        for number, row in enumerate(rows, start=1):
            case_id, k_text, p_text = row.rstrip("\n").split("\t")
            if case_id not in index:
                raise SystemExit(f"{path}:{number}: unknown id {case_id!r}")
            i = index[case_id]
            k = int(k_text)
            if k == first_k[i]:
                p_first[i] = float(p_text)
            if k == second_k[i]:
                p_second[i] = float(p_text)
    for name, values in (("first space", p_first), ("second space", p_second)):
        missing = np.flatnonzero(np.isnan(values))
        if missing.size:
            raise SystemExit(f"{path}: no p at the {name} for {cases[missing[0]]['id']} and {missing.size - 1} more")
        if values.min() < 0.0 or values.max() > 1.0:
            raise SystemExit(f"{path}: p at the {name} outside 0 to 1")
    return {
        "ids": [case["id"] for case in cases],
        "is_zh": np.array([case["language"] == "zh" for case in cases]),
        "category": np.array([case["category"] for case in cases]),
        "pinyin_like": np.array([case["language"] == "en" and case["first_segment_parses_as_pinyin"] for case in cases]),
        "has_second_space": np.array([has_second_space(case["stream"]) for case in cases]),
        "p_first": p_first,
        "p_second": p_second,
    }
