"""Evaluates one model as a re-ranker of the engine's readings and writes build/zh-lm/bench/results/NAME.json.

Rule. For a case with readings 0..n-1 (engine order), engine scores e_i and model log
probabilities l_i (natural log, from score.py), the combined score is c_i = e_i + w * l_i. Let j be
the first reading with the highest c. The keyboard shows reading j when c_j > c_0 + m, and the
engine's first reading 0 otherwise. A case without readings counts as wrong with character
accuracy 0. The model name "engine" means the engine alone (w = 0) and needs no scores.

Tuning. One setting (w, m) per model from the grid W x M below, chosen on the union of
zh-context.dev and tatoeba.dev by the count of right top-1 cases. A tie goes to the smaller w,
then to the larger m (the setting that changes the engine least). The two-fold check splits dev
by a hash of the twin group (the clean case and its slip twins share one context and one intended
text, so they stay in one half): tune on one half, read on the other.

Report on the TEST halves (zh-context.test, tatoeba.test and their union): top-1 exact share and
character accuracy (1 - edit distance / length of the intended text, floored at 0, as in
scripts/typing-evaluation/score.py), for the model and for the engine's first reading, per set,
per category group (clean; slip = every category except clean and fuzzy_sound; fuzzy_sound),
per category, per style, per length bin, and for zh-context with and without context. Each group
also gets the oracle share (intended text among the readings), repairs (engine first wrong, model
right), breaks (engine first right, model wrong), and a paired bootstrap 95% interval of the
top-1 gain over the engine (2,000 resamples of twin groups, seed 20261128).

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/evaluate.sh NAME
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

from bench_common import BENCH, ROOT, load_spec, read_jsonl, read_list

sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
from score import edit_distance, normalize  # noqa: E402

W_GRID = [0, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3]
M_GRID = [0, 1, 2, 4, 8]
DEV_SETS = ["zh-context.dev", "tatoeba.dev"]
TEST_SETS = ["zh-context.test", "tatoeba.test"]
RESAMPLES = 2000
SEED = 20261128


def group_of(case: dict) -> str:
    """The twin group: the case id without its category suffix. A clean case and its slip and
    fuzzy_sound twins share one context and one intended text, so they resample together."""
    suffix = "-" + case["category"]
    if not case["id"].endswith(suffix):
        raise SystemExit(f"{case['id']} does not end with its category {case['category']}")
    return case["id"][:-len(suffix)]


def fold_of(case: dict) -> int:
    return hashlib.sha1(group_of(case).encode("utf-8")).digest()[0] % 2


def category_group(category: str) -> str:
    return category if category in ("clean", "fuzzy_sound") else "slip"


class Cases:
    """The cases of some sets as arrays, with readings padded to the longest list."""

    def __init__(self, name: str, sets: list[str]):
        rows = []
        for set_name in sets:
            cases = read_list(set_name)
            if name == "engine":
                scores = {case["id"]: [0.0] * len(case["candidates"]) for case in cases}
            else:
                cache = {row["id"]: row for row in read_jsonl(BENCH / "scores" / name / f"{set_name}.jsonl")}
                scores = {}
                for case in cases:
                    if case["id"] not in cache:
                        raise SystemExit(f"{name} has no score for {case['id']}; run score.py {name} {set_name}")
                    if cache[case["id"]]["candidates"] != case["candidates"]:
                        raise SystemExit(f"{name}: the scored candidates of {case['id']} differ from the list")
                    scores[case["id"]] = cache[case["id"]]["lm_logprobs"]
            for case in cases:
                engine = case["engine_scores"]
                if any(later > earlier for earlier, later in zip(engine, engine[1:])):
                    raise SystemExit(f"{case['id']}: the engine scores are not best first")
                rows.append((case, engine, scores[case["id"]]))
        self.cases = [case for case, _, _ in rows]
        width = max(len(engine) for _, engine, _ in rows)
        count = len(rows)
        self.engine = np.full((count, width), -np.inf)
        self.lm = np.zeros((count, width))
        for index, (case, engine, lm) in enumerate(rows):
            self.engine[index, :len(engine)] = engine
            self.lm[index, :len(lm)] = lm
        self.has_reading = np.array([bool(case["candidates"]) for case in self.cases])
        self.rank = np.array([case["intended_rank"] for case in self.cases])
        # Character accuracy of every reading, so a choice of reading gives its accuracy at once.
        self.char = np.zeros((count, width))
        for index, case in enumerate(self.cases):
            intended = normalize("pinyin", case["intended"])
            for place, text in enumerate(case["candidates"]):
                distance = edit_distance(normalize("pinyin", text), intended)
                self.char[index, place] = max(0.0, 1 - distance / len(intended))

    def choose(self, w: float, m: float) -> np.ndarray:
        combined = np.where(np.isfinite(self.engine), self.engine + w * self.lm, -np.inf)
        best = np.argmax(combined, axis=1)
        rows = np.arange(len(self.cases))
        first = combined[:, 0]
        return np.where(combined[rows, best] > first + m, best, 0)

    def right(self, choice: np.ndarray) -> np.ndarray:
        return (choice == self.rank) & self.has_reading

    def char_accuracy(self, choice: np.ndarray) -> np.ndarray:
        return np.where(self.has_reading, self.char[np.arange(len(self.cases)), choice], 0.0)


def tune(cases: Cases, mask: np.ndarray, settings: list[tuple[float, float]]) -> tuple[tuple[float, float], dict]:
    table = {}
    for w, m in settings:
        table[(w, m)] = int(cases.right(cases.choose(w, m))[mask].sum())
    best = max(settings, key=lambda setting: (table[setting], -setting[0], setting[1]))
    return best, table


def bootstrap_gain(gain: np.ndarray, groups: list[str], rng: np.random.Generator) -> list[float]:
    names = {name: index for index, name in enumerate(dict.fromkeys(groups))}
    cluster = np.array([names[name] for name in groups])
    sums = np.bincount(cluster, weights=gain, minlength=len(names))
    sizes = np.bincount(cluster, minlength=len(names)).astype(float)
    draws = rng.integers(0, len(names), size=(RESAMPLES, len(names)))
    values = sums[draws].sum(axis=1) / sizes[draws].sum(axis=1)
    return [float(np.percentile(values, 2.5)), float(np.percentile(values, 97.5))]


def report(cases: Cases, choice: np.ndarray, mask: np.ndarray, rng: np.random.Generator) -> dict:
    engine_choice = np.zeros(len(cases.cases), dtype=int)
    model_right = cases.right(choice)[mask]
    engine_right = cases.right(engine_choice)[mask]
    count = int(mask.sum())
    gain = model_right.astype(float) - engine_right.astype(float)
    groups = [group_of(case) for case, keep in zip(cases.cases, mask) if keep]
    return {
        "cases": count,
        "top1": float(model_right.mean()), "engine_top1": float(engine_right.mean()),
        "char_accuracy": float(cases.char_accuracy(choice)[mask].mean()),
        "engine_char_accuracy": float(cases.char_accuracy(engine_choice)[mask].mean()),
        "oracle": float((cases.rank[mask] >= 0).mean()),
        "repairs": int((model_right & ~engine_right).sum()), "breaks": int((~model_right & engine_right).sum()),
        "gain": float(gain.mean()), "gain_95": bootstrap_gain(gain, groups, rng),
    }


def breakdowns(cases: Cases, choice: np.ndarray, rng: np.random.Generator) -> dict:
    def mask_of(test) -> np.ndarray:
        return np.array([bool(test(case)) for case in cases.cases])

    out = {"all": report(cases, choice, mask_of(lambda case: True), rng)}
    fields = {"category_group": lambda case: category_group(case["category"]), "category": lambda case: case["category"],
              "style": lambda case: case["style"], "length_bin": lambda case: case["length_bin"]}
    if any(case["set"].startswith("zh-context") for case in cases.cases):
        fields["context"] = lambda case: (None if not case["set"].startswith("zh-context")
                                          else "with context" if case["context"] else "without context")
    for field, key in fields.items():
        values = sorted({key(case) for case in cases.cases} - {None})
        out[field] = {value: report(cases, choice, mask_of(lambda case: key(case) == value), rng) for value in values}
    return out


def extra_results(name: str, spec: dict | None) -> dict:
    results = BENCH / "results"
    extra = {}
    bpc = results / f"{name}.bpc.json"
    if spec is None:
        return {"bpc": "n/a (engine alone)", "speed": "n/a (engine alone)"}
    if spec.get("hf_local_dir") is None:
        extra["bpc"] = "n/a (no Hugging Face weights)"
    elif bpc.exists():
        extra["bpc"] = json.loads(bpc.read_text(encoding="utf-8"))
    else:
        extra["bpc"] = "not run"
    speed = results / f"{name}.speed.json"
    extra["speed"] = json.loads(speed.read_text(encoding="utf-8")) if speed.exists() else "not run"
    return extra


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: evaluate.py NAME")
    name = sys.argv[1]
    spec = None if name == "engine" else load_spec(name)
    settings = [(0, 0)] if name == "engine" else [(w, m) for w in W_GRID for m in M_GRID]

    dev = Cases(name, DEV_SETS)
    everything = np.ones(len(dev.cases), dtype=bool)
    setting, table = tune(dev, everything, settings)
    folds = np.array([fold_of(case) for case in dev.cases])
    engine_dev = dev.right(np.zeros(len(dev.cases), dtype=int))
    two_fold = []
    for tuned in (0, 1):
        own, _ = tune(dev, folds == tuned, settings)
        other = folds != tuned
        best_other, other_table = tune(dev, other, settings)
        two_fold.append({
            "tuned_on_half": tuned, "setting": {"w": own[0], "m": own[1]},
            "read_on_other_half_top1": other_table[own] / int(other.sum()),
            "engine_top1_other_half": float(engine_dev[other].mean()),
            "best_setting_of_other_half": {"w": best_other[0], "m": best_other[1],
                                           "top1": other_table[best_other] / int(other.sum())},
            "full_dev_setting_on_other_half_top1": other_table[setting] / int(other.sum()),
        })

    rng = np.random.default_rng(SEED)
    test = {}
    for set_name in [*TEST_SETS, "test union"]:
        cases = Cases(name, TEST_SETS if set_name == "test union" else [set_name])
        test[set_name] = breakdowns(cases, cases.choose(*setting), rng)

    result = {
        "model": name, "spec": spec,
        "rule": "c_i = engine_i + w * lm_logprob_i; show argmax c when it beats c_0 by more than m, else the engine's first reading",
        "setting": {"w": setting[0], "m": setting[1]},
        "dev_union": {"cases": len(dev.cases), "top1": table[setting] / len(dev.cases),
                      "engine_top1": float(engine_dev.mean()),
                      "grid_top1": {f"w={w} m={m}": count / len(dev.cases) for (w, m), count in table.items()}},
        "two_fold_check": two_fold,
        "test": test,
        **extra_results(name, spec),
    }
    out = BENCH / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    def part(set_name: str) -> str:
        entry = test[set_name]["all"]
        low, high = entry["gain_95"]
        return (f"{set_name} top1 {entry['top1']:.4f} (engine {entry['engine_top1']:.4f}, gain {entry['gain']:+.4f} "
                f"[{low:+.4f}, {high:+.4f}], repairs {entry['repairs']}, breaks {entry['breaks']})")

    bpc = result["bpc"]
    bpc_text = f"BPC {bpc['bpc']:.3f}" if isinstance(bpc, dict) else f"BPC {bpc}"
    speed = result["speed"]
    speed_text = (f"speed median {speed['median_ms']:.1f} ms p95 {speed['p95_ms']:.1f} ms" if isinstance(speed, dict)
                  else f"speed {speed}")
    line = f"{name}: w={setting[0]} m={setting[1]}; " + "; ".join(part(s) for s in TEST_SETS) + f"; {bpc_text}; {speed_text}"
    (out / f"{name}.summary.txt").write_text(line + "\n", encoding="utf-8")
    print(line)


if __name__ == "__main__":
    main()
