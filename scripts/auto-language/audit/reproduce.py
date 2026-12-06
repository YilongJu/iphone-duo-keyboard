"""Reproduces part of a shipped prediction file from the current detector code.

The script fits a fresh detector on cases/dev.jsonl, takes a random sample of streams from one
half, puts every prefix of those streams in one shuffled list, and calls p_chinese in that
order. A shuffled order breaks any state that carries from one call to the next, so a match also
shows that p depends only on the prefix. The script compares each p with the shipped file
(exact equality and largest difference) and counts the prefixes whose side of the dev 1%
first-space cut changes. The script writes nothing to predictions/ or results/.

For engine_native the script reads the stored engine feature tables (the C engine output) and
reruns only the Python logistic layer, over every prefix of the half.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/audit/reproduce.py \
        detectors.rules:RulesG rules_g_chinese_words test 400
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/reproduce.py engine_native engine_native_mixed test
"""
import importlib
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "detectors"))


def read_cases(split):
    return [json.loads(line) for line in (ROOT / "cases" / f"{split}.jsonl").open(encoding="utf-8")]


def read_file(method, split):
    table = {}
    with (ROOT / "predictions" / f"{method}.{split}.tsv").open(encoding="utf-8") as handle:
        for line in handle:
            case_id, k, p = line.rstrip("\n").split("\t")
            table[(case_id, int(k))] = float(p)
    return table


def first_space_cut(method):
    return json.loads((ROOT / "audit" / "recount_output.json").read_text(encoding="utf-8"))[method]["cuts"]["first_space"]["1%"]


def compare(method, split, pairs, shipped):
    cut = first_space_cut(method)
    exact = sum(1 for key, value in pairs if value == shipped[key])
    largest = max(abs(value - shipped[key]) for key, value in pairs)
    flips = sum(1 for key, value in pairs if (value > cut) != (shipped[key] > cut))
    print(f"{method} {split}: {len(pairs)} prefixes, {exact} exactly equal, largest difference {largest:.3e}, "
          f"{flips} change side of the dev 1% first-space cut ({cut!r})")
    return exact == len(pairs)


def reproduce_detector(spec, method, split, streams, seed=20261206):
    module_name, class_name = spec.split(":")
    detector = getattr(importlib.import_module(module_name), class_name)()
    if detector.name != method:
        raise SystemExit(f"{spec} is named {detector.name}, expected {method}")
    start = time.perf_counter()
    detector.fit(read_cases("dev"))
    print(f"{method}: fit on dev in {time.perf_counter() - start:.1f} s, size_bytes {detector.size_bytes()}")
    cases = read_cases(split)
    rng = random.Random(seed)
    sample = rng.sample(cases, streams) if streams < len(cases) else cases
    keys = [(case["id"], k, case["stream"][:k]) for case in sample for k in range(1, len(case["stream"]) + 1)]
    rng.shuffle(keys)
    start = time.perf_counter()
    pairs = [((case_id, k), float(detector.p_chinese(prefix))) for case_id, k, prefix in keys]
    print(f"  {len(keys)} shuffled calls in {time.perf_counter() - start:.1f} s")
    return compare(method, split, pairs, read_file(method, split))


def reproduce_engine_native(method, split):
    import benchmark
    import engine_native
    dev_cases = benchmark.load_cases("dev")
    detector = engine_native.Detector(method, engine_native.VARIANTS[method])
    detector.fit(dev_cases, engine_native.load_features("dev"))
    table = engine_native.load_features(split)
    logits = detector.segment_logits(table)
    cases = dev_cases if split == "dev" else benchmark.load_cases(split)
    pairs = []
    for case in cases:
        for k in range(1, len(case["stream"]) + 1):
            pairs.append(((case["id"], k), engine_native.probability(detector.prefix_logit(case["stream"][:k], logits))))
    return compare(method, split, pairs, read_file(method, split))


def main():
    if sys.argv[1] == "engine_native":
        ok = reproduce_engine_native(sys.argv[2], sys.argv[3])
    else:
        spec, method, split, streams = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
        ok = reproduce_detector(spec, method, split, streams)
    print("REPRODUCED" if ok else "NOT REPRODUCED")


if __name__ == "__main__":
    main()
