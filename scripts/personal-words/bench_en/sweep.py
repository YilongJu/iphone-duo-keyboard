"""Stage A sweep of the English benchmark: replays every person whose precompute file exists over
a settings grid, and reports each setting against the baseline per corpus and pooled, with a
paired significance test.

Settings file: as replay.py, but strict. Every line other than the baseline must give every field
of store.Settings under "store" (make_grid.py writes such files), and both "personal_weight" and
"prediction_weight".

Rates are pooled from counts: the sum of the numerators over the sum of the denominators.

Significance, for each setting against the baseline, per scope (each corpus split and "pooled"):
    - the per-person differences of the rate (setting minus baseline);
    - the count of persons that improve, that get worse and that stay the same, and the exact
      two-sided sign test over the persons that change;
    - a paired bootstrap over persons: draw persons with replacement, take the difference of the
      pooled rates, and give the 2.5 and 97.5 percentiles (--person-bootstrap draws);
    - optional, a paired bootstrap over sentences inside each person (--sentence-bootstrap
      draws). It shows the noise of the text of the persons in hand, which matters while there
      are few persons, and says nothing about other persons.

Flags:
    strip_unsure  the share of strip calls where a store word below the precompute's cut of 50
                  predicted words could still reach the first 6 (README, "What stage A
                  emulates") is above --unsure-limit. The strip numbers of that setting are
                  unsure in stage A.
    cover         the share of words with a cover miss is above --cover-limit.
    few_persons   fewer than 10 persons in the scope: the person interval is weak.

Usage, in WSL from this folder:
    nice -n 19 python3 sweep.py --settings settings/pilot.jsonl --workers 2 --name pilot hn/dev blogs/dev
Writes build/personal-words/bench_en/results/sweep-<name>.json and sweep-<name>.md.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import random
import time
from multiprocessing import Pool
from pathlib import Path

import sim
from sim import rerank, personal_store
from replay import replay_person

TOP_FIELDS = {"name", "store", "personal_weight", "prediction_weight"}
STRIP_KEYS = [f"k{k}j{j}" for k in sim.STRIP_SIZES for j in sim.STRIP_LETTERS]
# Ratio metrics: name -> True when lower is better.
RATIOS = {"word_error_rate": True, "false_correction_rate": True, "slip_fix_rate": False}
RATIOS.update({f"strip_{key}": False for key in STRIP_KEYS})
for _k in sim.STRIP_SIZES:
    RATIOS[f"strip_saved_k{_k}_j1"] = False
    RATIOS[f"strip_saved_k{_k}_j12"] = False
TESTED = ["word_error_rate", "false_correction_rate", "strip_k3j1", "strip_k6j1", "strip_saved_k3_j12"]
COUNTS = ["words", "wrong", "false_corrections", "slipped", "slips_fixed", "repeat_words", "repeat_wrong",
          "harm", "gain", "strip_unsure", "cover_misses", "lm_misses", "engine_misses", "type_errors"]


def store_field_names() -> set[str]:
    return {"lambda" if f.name == "lambda_" else f.name for f in dataclasses.fields(personal_store.Settings)}


def load_strict(path: Path) -> list[dict]:
    settings = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    names = [s["name"] for s in settings]
    if len(set(names)) != len(names):
        raise SystemExit("two settings share a name")
    baselines = [s for s in settings if s["name"] == "baseline"]
    if len(baselines) != 1 or baselines[0].get("store") is not None:
        raise SystemExit("the settings need one line named baseline with store null")
    fields = store_field_names()
    for s in settings:
        unknown = set(s) - TOP_FIELDS
        if unknown:
            raise SystemExit(f"setting {s['name']}: unknown fields {sorted(unknown)}")
        if s["name"] == "baseline":
            continue
        if s.get("store") is None:
            raise SystemExit(f"setting {s['name']}: only the baseline may have store null")
        missing, extra = fields - set(s["store"]), set(s["store"]) - fields
        if missing or extra:
            raise SystemExit(f"setting {s['name']}: store fields missing {sorted(missing)}, unknown {sorted(extra)}")
        for top in ("personal_weight", "prediction_weight"):
            if top not in s:
                raise SystemExit(f"setting {s['name']}: {top} is missing")
        settings_object = sim.store_settings(s["store"])
        settings_object.validate()
        if settings_object.mode == personal_store.INTERPOLATE:
            raise SystemExit(f"setting {s['name']}: stage A emulates mode 1 (mdi, count) only")
    settings.sort(key=lambda s: s["name"] != "baseline")
    return settings


def word_parts(r: sim.WordResult) -> dict[str, tuple[float, float]]:
    """(numerator, denominator) of every ratio metric for one word."""
    out = {
        "word_error_rate": (float(not r.right), 1.0),
        "false_correction_rate": (float(not r.slipped and not r.right), float(not r.slipped)),
        "slip_fix_rate": (float(r.slipped and r.right), float(r.slipped)),
    }
    for key in STRIP_KEYS:
        out[f"strip_{key}"] = (float(r.strip.get(key, False)), float(key in r.strip))
    keystrokes = len(r.clean) + 1.0
    for k in sim.STRIP_SIZES:
        j1 = len(r.clean) - 1 if r.strip.get(f"k{k}j1") else 0
        j12 = 0
        for j in sim.STRIP_LETTERS:
            if r.strip.get(f"k{k}j{j}"):
                j12 = len(r.clean) - j
                break
        out[f"strip_saved_k{k}_j1"] = (float(j1), keystrokes)
        out[f"strip_saved_k{k}_j12"] = (float(j12), keystrokes)
    return out


def sentence_sums(results: list[sim.WordResult]) -> dict[str, list[list[float]]]:
    """metric -> [[numerator, denominator], ...] per sentence, in sentence order."""
    order: dict[int, int] = {}
    sums: dict[str, list[list[float]]] = {m: [] for m in RATIOS}
    for r in results:
        if r.sentence not in order:
            order[r.sentence] = len(order)
            for m in RATIOS:
                sums[m].append([0.0, 0.0])
        i = order[r.sentence]
        for m, (n, d) in word_parts(r).items():
            sums[m][i][0] += n
            sums[m][i][1] += d
    return sums


def run_person(task):
    # A SystemExit inside a Pool worker ends the worker without a result, and pool.map then waits
    # for ever. A RuntimeError reaches the parent and stops the run.
    try:
        return replay_one(task)
    except SystemExit as error:
        raise RuntimeError(f"{task[0]} {Path(task[1]).stem}: {error}") from None


def replay_one(task):
    part, path, strip_root, settings, sentences = task
    corpus, split = part.split("/")
    data = sim.load_person(Path(path), Path(strip_root), corpus, split)
    stream = sim.load_stream(sim.STREAMS / corpus / split / f"{Path(path).stem}.jsonl")[:sentences]
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    baseline = None
    out = {"part": part, "person": Path(path).stem, "settings": {}, "seconds": 0.0}
    for setting in settings:
        started = time.monotonic()
        results, counters = replay_person(data, stream, setting, capitals)
        out["seconds"] += time.monotonic() - started
        row = sim.metrics(results, baseline)
        row.update(counters)
        row["strip_calls"] = sum(1 for r in results for j in sim.STRIP_LETTERS if f"k3j{j}" in r.strip)
        if setting["name"] == "baseline":
            baseline = results
            row["harm"] = row["gain"] = 0
        out["settings"][setting["name"]] = {"row": row, "sentences": sentence_sums(results)}
    print(f"{part} {out['person']}: {len(settings)} settings in {out['seconds']:.0f} s", flush=True)
    return out


# ---- Statistics ----

def percentile(sorted_values: list[float], q: float) -> float:
    position = q * (len(sorted_values) - 1)
    low = math.floor(position)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (position - low)


def sign_test(better: int, worse: int) -> float | None:
    n = better + worse
    if n == 0:
        return None
    k = min(better, worse)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def paired_bootstrap(units: list[tuple[float, float, float]], draws: int, rng: random.Random):
    """units: (setting numerator, baseline numerator, denominator) per unit. The denominators of
    the setting and the baseline are equal for every ratio metric here, because they depend only
    on the clean words. Returns the 95% interval of the difference of the pooled rates."""
    if len(units) < 2 or draws == 0:
        return None
    diffs = [u[0] - u[1] for u in units]
    dens = [u[2] for u in units]
    n = len(units)
    values = []
    for _ in range(draws):
        picks = rng.choices(range(n), k=n)
        den = sum(dens[i] for i in picks)
        if den == 0:
            continue
        values.append(sum(diffs[i] for i in picks) / den)
    values.sort()
    return [percentile(values, 0.025), percentile(values, 0.975)]


def compare(persons: list[dict], name: str, metric: str, person_draws: int, sentence_draws: int, seed: int):
    lower_better = RATIOS[metric]
    per_person, units = [], []
    better = worse = same = 0
    for p in persons:
        s_rows, b_rows = p["settings"][name]["sentences"][metric], p["settings"]["baseline"]["sentences"][metric]
        sn, bn = sum(x[0] for x in s_rows), sum(x[0] for x in b_rows)
        den = sum(x[1] for x in b_rows)
        if abs(den - sum(x[1] for x in s_rows)) > 1e-9:
            raise SystemExit(f"{name} {metric}: the denominators of the setting and the baseline differ")
        if den == 0:
            continue
        diff = (sn - bn) / den
        per_person.append(diff)
        units.append((sn, bn, den))
        if abs(diff) < 1e-12:
            same += 1
        elif (diff < 0) == lower_better:
            better += 1
        else:
            worse += 1
    total = sum(u[2] for u in units)
    out = {
        "difference": (sum(u[0] for u in units) - sum(u[1] for u in units)) / total if total else None,
        "per_person": per_person, "better": better, "worse": worse, "same": same,
        "sign_test_p": sign_test(better, worse),
        "person_interval": paired_bootstrap(units, person_draws, random.Random(seed)),
    }
    if sentence_draws:
        rng = random.Random(seed + 1)
        values = []
        strata = []
        for p in persons:
            s_rows, b_rows = p["settings"][name]["sentences"][metric], p["settings"]["baseline"]["sentences"][metric]
            strata.append(([s[0] - b[0] for s, b in zip(s_rows, b_rows)], [b[1] for b in b_rows]))
        for _ in range(sentence_draws):
            d = den = 0.0
            for diffs, dens in strata:
                picks = rng.choices(range(len(diffs)), k=len(diffs))
                d += sum(diffs[i] for i in picks)
                den += sum(dens[i] for i in picks)
            if den:
                values.append(d / den)
        values.sort()
        out["sentence_interval"] = [percentile(values, 0.025), percentile(values, 0.975)]
    return out


def summarise(persons: list[dict], settings: list[dict], args) -> dict:
    out = {}
    for s in settings:
        name = s["name"]
        rows = [p["settings"][name]["row"] for p in persons]
        counts = {k: sum(r.get(k, 0) for r in rows) for k in COUNTS + ["strip_calls"]}
        rates = {}
        for m in RATIOS:
            num = sum(x[0] for p in persons for x in p["settings"][name]["sentences"][m])
            den = sum(x[1] for p in persons for x in p["settings"][name]["sentences"][m])
            rates[m] = num / den if den else None
        flags = []
        unsure_share = counts["strip_unsure"] / counts["strip_calls"] if counts["strip_calls"] else 0.0
        cover_share = counts["cover_misses"] / counts["words"] if counts["words"] else 0.0
        if unsure_share > args.unsure_limit:
            flags.append("strip_unsure")
        if cover_share > args.cover_limit:
            flags.append("cover")
        if len(persons) < 10:
            flags.append("few_persons")
        entry = {"persons": len(persons), **counts, **rates, "strip_unsure_share": unsure_share,
                 "cover_miss_share": cover_share, "flags": flags}
        if name != "baseline":
            entry["tests"] = {m: compare(persons, name, m, args.person_bootstrap, args.sentence_bootstrap, args.seed)
                              for m in TESTED}
        out[name] = entry
    return out


# ---- Report ----

def pct(x, digits=2):
    return "-" if x is None else f"{100 * x:.{digits}f}"


def signed_pct(x, digits=2):
    return "-" if x is None else f"{100 * x:+.{digits}f}"


def interval(i, digits=2):
    return "-" if not i else f"[{100 * i[0]:+.{digits}f}, {100 * i[1]:+.{digits}f}]"


def markdown(report: dict) -> str:
    lines = [f"# English stage A sweep: {report['name']}", "",
             f"Settings file: `{report['settings_file']}`. Persons: "
             + ", ".join(f"{part} {len(v)}" for part, v in report["persons"].items()) + ".",
             "Rates are in percent. A difference is setting minus baseline, in percentage points.",
             f"Person interval: paired bootstrap over persons ({report['person_bootstrap']} draws). "
             f"Sentence interval: paired bootstrap over sentences inside each person "
             f"({report['sentence_bootstrap']} draws). better/worse: persons whose rate improves or gets worse.",
             "Flag `strip_unsure`: strip numbers unsure in stage A (store words below the precompute's cut). "
             "Flag `few_persons`: fewer than 10 persons, the person interval is weak.", ""]
    for scope, table in report["scopes"].items():
        order = sorted(table, key=lambda n: (n != "baseline", table[n]["word_error_rate"]))
        lines += [f"## {scope}: word errors", "",
                  "| setting | WER | WER diff | person interval | sentence interval | better/worse | sign p | "
                  "false corr. | slips fixed | repeat wrong/words | harm | gain | flags |",
                  "| --- | ---: | ---: | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"]
        for n in order:
            e = table[n]
            t = e.get("tests", {}).get("word_error_rate")
            lines.append(" | ".join([
                f"| {n}", pct(e["word_error_rate"], 3), signed_pct(t["difference"], 3) if t else "-",
                interval(t["person_interval"], 3) if t else "-",
                interval(t.get("sentence_interval"), 3) if t else "-",
                f"{t['better']}/{t['worse']}" if t else "-",
                f"{t['sign_test_p']:.2f}" if t and t["sign_test_p"] is not None else "-",
                str(e["false_corrections"]), f"{e['slips_fixed']}/{e['slipped']}",
                f"{e['repeat_wrong']}/{e['repeat_words']}", str(e["harm"]), str(e["gain"]),
                ", ".join(f for f in e["flags"] if f != "few_persons") or "-"]) + " |")
        lines += ["", f"## {scope}: prediction strip", "",
                  "| setting | top-3 j1 | top-3 j2 | top-6 j1 | top-6 j2 | saved k3 j1 | saved k3 j1-2 | "
                  "saved k6 j1 | saved k6 j1-2 | top-3 j1 diff | its person interval | saved k3 j1-2 diff | "
                  "its person interval | unsure calls |",
                  "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | --- | ---: |"]
        for n in order:
            e = table[n]
            a = e.get("tests", {}).get("strip_k3j1")
            b = e.get("tests", {}).get("strip_saved_k3_j12")
            mark = " (unsure)" if "strip_unsure" in e["flags"] else ""
            lines.append(" | ".join([
                f"| {n}{mark}", pct(e["strip_k3j1"]), pct(e["strip_k3j2"]), pct(e["strip_k6j1"]), pct(e["strip_k6j2"]),
                pct(e["strip_saved_k3_j1"]), pct(e["strip_saved_k3_j12"]), pct(e["strip_saved_k6_j1"]),
                pct(e["strip_saved_k6_j12"]), signed_pct(a["difference"]) if a else "-",
                interval(a["person_interval"]) if a else "-", signed_pct(b["difference"]) if b else "-",
                interval(b["person_interval"]) if b else "-", pct(e["strip_unsure_share"], 1)]) + " |")
        lines.append("")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--name", required=True, help="results go to sweep-<name>.json and .md")
    parser.add_argument("--precompute", type=Path, default=sim.OUT / "precompute")
    parser.add_argument("--strip", type=Path, default=sim.OUT / "strip", help="repaired strip files of repair_strip.py")
    parser.add_argument("--results", type=Path, default=sim.OUT / "results")
    parser.add_argument("--sentences", type=int, help="first sentences per person (must match the precompute)")
    parser.add_argument("--persons", type=int, help="at most this many persons per split, in name order")
    parser.add_argument("--workers", type=int, required=True, help="processes, one person each")
    parser.add_argument("--person-bootstrap", type=int, default=2000)
    parser.add_argument("--sentence-bootstrap", type=int, default=0)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--unsure-limit", type=float, default=0.01)
    parser.add_argument("--cover-limit", type=float, default=0.01)
    parser.add_argument("parts", nargs="+", help="corpus/split, for example hn/dev")
    args = parser.parse_args()
    settings = load_strict(args.settings)
    tasks = []
    for part in args.parts:
        folder = args.precompute / part
        files = sorted(p for p in folder.glob("*.json") if not p.name.startswith("state"))[:args.persons]
        if not files:
            raise SystemExit(f"no finished persons in {folder}")
        for p in files:
            if not (args.strip / part / p.name).exists():
                raise SystemExit(f"no repaired strip file {args.strip / part / p.name}: run repair_strip.py {part}")
        tasks += [(part, str(p), str(args.strip), settings, args.sentences) for p in files]
    started = time.monotonic()
    with Pool(args.workers) as pool:
        persons = pool.map(run_person, tasks, chunksize=1)
    replay_seconds = time.monotonic() - started
    by_part: dict[str, list[dict]] = {}
    for p in persons:
        by_part.setdefault(p["part"], []).append(p)
    scopes = {part: summarise(rows, settings, args) for part, rows in by_part.items()}
    if len(by_part) > 1:
        scopes["pooled"] = summarise(persons, settings, args)
    report = {
        "name": args.name, "settings_file": str(args.settings), "settings": settings,
        "persons": {part: [p["person"] for p in rows] for part, rows in by_part.items()},
        "person_bootstrap": args.person_bootstrap, "sentence_bootstrap": args.sentence_bootstrap, "seed": args.seed,
        "unsure_limit": args.unsure_limit, "cover_limit": args.cover_limit, "scopes": scopes,
        "per_person": {f"{p['part']}/{p['person']}": {n: v["row"] for n, v in p["settings"].items()} for p in persons},
        "seconds": {"wall": time.monotonic() - started, "replay_wall": replay_seconds,
                    "replay_cpu_sum": sum(p["seconds"] for p in persons)},
    }
    args.results.mkdir(parents=True, exist_ok=True)
    json_path = args.results / f"sweep-{args.name}.json"
    md_path = args.results / f"sweep-{args.name}.md"
    json_path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    print(f"wrote {json_path} and {md_path}; {report['seconds']}")


if __name__ == "__main__":
    main()
