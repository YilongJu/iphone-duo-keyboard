"""Prints the row of design P1 (t = 0.6) and of design W (t = 0.6, Tw = 0.1) at the first
boundary of 12 dev clauses, beside the clause, to check the phrases by eye.

Usage, in WSL from the worktree root: python3 scripts/zh-lm/predict/show_phrases.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import simulate  # noqa: E402
import simulate_phrases  # noqa: E402

encode, lines = simulate.read_vocabulary()
dictionary = simulate.Dictionary()
predictable = {word for word in dictionary.words if len(word) == 1}
model = simulate_phrases.CompactModel(2, lines, predictable)
designs = simulate_phrases.Designs(dictionary, encode, model)
cases = [case for case in simulate.read_cases("dev") if case["context"]][::120][:12]
for case in cases:
    p1, _ = designs.items("P1", {"t": 0.6}, case["context"])
    w, _ = designs.items("W", {"t": 0.6, "tw": 0.1}, case["context"])
    print(f"...{case['context'][-14:]} | {case['intended']}")
    print(f"    P1: {' '.join(p1[:6])}")
    print(f"    W:  {' '.join(w[:6])}")
model.process.stdin.close()
model.process.wait()
