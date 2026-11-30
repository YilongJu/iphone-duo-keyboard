"""Runs simulate.py's designs on the first 40 dev clauses at k = 5 and prints each design's
predictions at the first boundary of three clauses, to check the parts before the full run.

Usage, in WSL from the worktree root: python3 scripts/zh-lm/predict/smoke.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import simulate  # noqa: E402

encode, lines = simulate.read_vocabulary()
dictionary = simulate.Dictionary()
model = simulate.Model(2)
predictor = simulate.Predictor(dictionary, encode, lines, model)
cases = simulate.read_cases("dev")[::50][:40]
print("unigram:", dictionary.unigram)
for case in cases[:3]:
    print(case["context"][-20:], "|", case["intended"], "| cut:", dictionary.segment(case["intended"]))
    for design in simulate.DESIGNS:
        print("  ", design, predictor.predict(design, case["context"]))
for design in simulate.DESIGNS:
    used = sum(simulate.simulate(predictor, dictionary, design, case, 5)[0] for case in cases)
    without = sum(simulate.baseline(dictionary, case) for case in cases)
    print(design, "KSR", round(1 - used / without, 4))
print("reads", model.reads, "cut reached", predictor.cut_reached, "boundaries", predictor.boundaries)
