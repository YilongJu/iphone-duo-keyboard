"""Checks the choice rule of evaluate.py (Cases.choose) on hand-made cases.

Rule: c_i = e_i + w * l_i; show the first argmax j of c when c_j > c_0 + m, else reading 0.
Usage (WSL): ~/venvs/zh-lm-convert/bin/python scripts/zh-lm/bench/check_rule/check_rule.py
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluate import Cases  # noqa: E402

cases = object.__new__(Cases)
cases.cases = [{}, {}, {}, {}]
cases.engine = np.array([[-1.0, -2.0, -3.0], [-1.0, -2.0, -np.inf], [-1.0, -1.0, -5.0], [-np.inf, -np.inf, -np.inf]])
cases.lm = np.array([[-10.0, -4.0, -1.0], [-5.0, -1.0, 0.0], [-3.0, -3.0, -3.0], [0.0, 0.0, 0.0]])
checks = [
    # (w, m, expected choices)
    (0, 0, [0, 0, 0, 0]),       # w = 0 keeps the engine, also on a tie of engine scores
    (1, 0, [2, 1, 0, 0]),       # case 0: c = -11, -6, -4 -> 2; case 1: c = -6, -3, padded -> 1
    (1, 3, [2, 0, 0, 0]),       # case 0: -4 > -11 + 3; case 1: -3 > -6 + 3 is false -> 0
    (1, 8, [0, 0, 0, 0]),       # case 0: -4 > -11 + 8 = -3 is false
    (0.5, 0, [2, 1, 0, 0]),     # case 0: -6, -4, -3.5 -> 2
]
for w, m, expected in checks:
    got = cases.choose(w, m).tolist()
    if got != expected:
        raise SystemExit(f"w={w} m={m}: got {got}, expected {expected}")
print(f"all {len(checks)} rule checks passed")
