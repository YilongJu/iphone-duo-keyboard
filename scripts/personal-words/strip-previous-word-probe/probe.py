"""Probe of the previous word that the English benchmark gives the prediction strip.

For every finished person of the given parts it prints:
  - sim: strip calls that sim.simulate makes, and how many of them carry a non-empty previous word;
  - precompute: strip keys in the precompute file, and how many have a non-empty previous word;
  - repaired: the same count in build/personal-words/bench_en/strip/<corpus>/<split>/<person>.json,
    when that file exists.

Usage, in WSL from scripts/personal-words/bench_en:
    python3 ../strip-previous-word-probe/probe.py hn/dev blogs/dev
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench_en"))
import sim  # noqa: E402
from sim import rerank  # noqa: E402


def main():
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    for part in sys.argv[1:]:
        corpus, split = part.split("/")
        folder = sim.OUT / "precompute" / corpus / split
        for path in sorted(p for p in folder.glob("*.json") if not p.name.startswith("state")):
            data = json.loads(path.read_text(encoding="utf-8"))
            stream = sim.load_stream(sim.STREAMS / corpus / split / f"{path.stem}.jsonl")
            calls = []

            def strip(values, previous_word, prefix, weight):
                calls.append((previous_word, prefix))
                return [], True

            sim.simulate(stream, sim.ReplayEngine(data), sim.CachedModel(data["lm"], data["stock"]), capitals,
                         None, 0.0, strip=strip)
            with_previous = sum(1 for p, _ in calls if p)
            keys = list(data["predict"])
            key_previous = sum(1 for k in keys if k.split("\t", 1)[0])
            print(f"{part} {path.stem} sim: {len(calls)} strip calls, {with_previous} with a previous word, "
                  f"{len({c for c in calls})} distinct keys")
            print(f"{part} {path.stem} precompute: {len(keys)} strip keys, {key_previous} with a previous word")
            repaired = sim.OUT / "strip" / corpus / split / f"{path.stem}.json"
            if repaired.exists():
                strip_data = json.loads(repaired.read_text(encoding="utf-8"))
                rkeys = list(strip_data["predict"])
                print(f"{part} {path.stem} repaired: {len(rkeys)} strip keys, "
                      f"{sum(1 for k in rkeys if k.split(chr(9), 1)[0])} with a previous word")
            else:
                print(f"{part} {path.stem} repaired: no file {repaired}")


if __name__ == "__main__":
    main()
