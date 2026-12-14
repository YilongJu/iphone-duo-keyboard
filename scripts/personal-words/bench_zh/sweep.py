"""Stage A sweep: replay over a settings grid, with a paired test of each setting against the
baseline where the persons are the unit (README.md, "Sweep").

    python3 sweep.py SETTINGS.json --split dev [--corpora zhihu,v2ex] [--persons a,b] [--partial]
        [--out NAME] [--resamples 10000] [--seed 1]

The settings file is the replay format, plus an optional "grids" list. Each grid expands to one
setting per combination of its axes:

    "grids": [{"prefix": "count", "base": {"old_memory": true, "store": {"mode": "count"}},
               "axes": {"store.gamma": [0.5, 1.0], "min_chars": [1, 2]}}]

An axis is a harness field or "store.<field>". A grid setting is base, then the axis values, on
top of the defaults, and is named prefix plus "-field=value" per axis. Writes
build/personal-words/bench_zh/results/<NAME>.json and <NAME>.md.
"""
from __future__ import annotations

import argparse
import copy
import itertools
import json
import pathlib
import random
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from common import OUT
from replay import finished_persons, load_person, run_person, setting_record
from simulate import HARNESS_FIELDS, STORE_FIELDS, read_settings, summarize

TOP_FIELDS = {"baseline", "defaults", "settings", "grids"}
GRID_FIELDS = {"prefix", "base", "axes"}


def expand(document: dict) -> dict:
    """The settings file with its grids written out as plain settings."""
    unknown = set(document) - TOP_FIELDS
    if unknown:
        raise ValueError(f"the settings file has unknown fields {sorted(unknown)}")
    out = {key: copy.deepcopy(document[key]) for key in ("baseline", "defaults", "settings")}
    for grid in document.get("grids", []):
        unknown = set(grid) - GRID_FIELDS
        missing = GRID_FIELDS - set(grid)
        if unknown or missing:
            raise ValueError(f"grid {grid.get('prefix')}: unknown fields {sorted(unknown)}, missing {sorted(missing)}")
        axes = list(grid["axes"].items())
        for name, values in axes:
            field = name[len("store."):] if name.startswith("store.") else name
            known = STORE_FIELDS if name.startswith("store.") else HARNESS_FIELDS
            if field not in known:
                raise ValueError(f"grid {grid['prefix']}: unknown axis {name}")
            if not values:
                raise ValueError(f"grid {grid['prefix']}: axis {name} has no values")
        for combination in itertools.product(*(values for _, values in axes)):
            setting = copy.deepcopy(grid["base"])
            label = [grid["prefix"]]
            for (name, _), value in zip(axes, combination):
                if name.startswith("store."):
                    if setting.get("store", {}) is None:
                        raise ValueError(f"grid {grid['prefix']}: a store axis on a setting with no store")
                    setting.setdefault("store", {})[name[len("store."):]] = value
                else:
                    setting[name] = value
                label.append(f"{name.split('.')[-1]}={value}")
            setting["name"] = "-".join(label)
            out["settings"].append(setting)
    return out


def bootstrap(pairs: list[tuple[float, float, int]], resamples: int, rng: random.Random) -> tuple[float, float]:
    """95% interval of the pooled difference sum(a - b) / sum(n), with the persons resampled.
    pairs: (setting count, baseline count, units) per person."""
    k = len(pairs)
    stats = []
    for _ in range(resamples):
        da = dn = 0.0
        for _ in range(k):
            a, b, n = pairs[rng.randrange(k)]
            da += a - b
            dn += n
        stats.append(da / dn)
    stats.sort()
    return stats[int(0.025 * resamples)], stats[min(resamples - 1, int(0.975 * resamples))]


def paired(per: dict, base: dict, keys: list, resamples: int, seed: int) -> dict:
    """The paired comparison of one setting with the baseline over the persons in keys."""
    out = {"persons": len(keys)}
    measures = {
        "first_accuracy": lambda r: (sum(u.first_right for u in r.units), len(r.units)),
        "char_accuracy": lambda r: (sum(u.char_right for u in r.units), sum(u.chars for u in r.units)),
        "first_occurrence_accuracy": lambda r: (sum(u.first_right for u, k in zip(r.units, r.occurrence) if k == 1),
                                                sum(1 for k in r.occurrence if k == 1)),
        "picks_per_unit": lambda r: (sum(u.picks for u in r.units), len(r.units)),
    }
    for name, measure in measures.items():
        rows = []
        for key in keys:
            a, n = measure(per[key])
            b, m = measure(base[key])
            if n != m:
                raise AssertionError(f"{key}: a setting and the baseline differ in {name} units")
            rows.append((a, b, n))
        total = sum(n for _, _, n in rows)
        differences = [(a - b) / n if n else 0.0 for a, b, n in rows]
        low, high = bootstrap(rows, resamples, random.Random(seed))
        # A person is better when the setting raises the measure; for picks, when it lowers it.
        sign = -1 if name == "picks_per_unit" else 1
        out[name] = {
            "difference": sum(a - b for a, b, _ in rows) / total,
            "interval_95": [low, high],
            "per_person": differences,
            "better": sum(1 for d in differences if sign * d > 0),
            "worse": sum(1 for d in differences if sign * d < 0),
        }
    return out


def fmt(x, digits=4):
    return "-" if x is None else f"{x:.{digits}f}"


def table(report: dict, group: str) -> list[str]:
    lines = [f"### {group}", "",
             "| setting | first | Δfirst (95% interval) | better/worse | picks | chars | Δchars | repeat | N=1 | ΔN=1 | N=2 | N=3 | N=4+ | r→w | w→r |",
             "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for name, entry in report["settings"].items():
        s = entry[group]
        t = entry["paired"][group]
        n = s["by_occurrence"]
        f = t["first_accuracy"]
        lines.append(
            f"| {name} | {fmt(s['first_accuracy'])} | {f['difference'] * 100:+.2f} "
            f"({f['interval_95'][0] * 100:+.2f}, {f['interval_95'][1] * 100:+.2f}) | {f['better']}/{f['worse']} | "
            f"{fmt(s['picks_per_unit'], 3)} | {fmt(s['char_accuracy'])} | {t['char_accuracy']['difference'] * 100:+.2f} | "
            f"{fmt(s['repeat_error_rate'])} | {fmt(n['1']['first_accuracy'])} | "
            f"{t['first_occurrence_accuracy']['difference'] * 100:+.2f} | {fmt(n['2']['first_accuracy'])} | "
            f"{fmt(n['3']['first_accuracy'])} | {fmt(n['4+']['first_accuracy'])} | "
            f"{fmt(s['right_to_wrong'])} | {fmt(s['wrong_to_right'])} |")
    return lines + [""]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("settings")
    parser.add_argument("--corpora", default="zhihu,v2ex")
    parser.add_argument("--split", required=True)
    parser.add_argument("--persons", default="")
    parser.add_argument("--partial", action="store_true", help="also use the finished start of unfinished persons")
    parser.add_argument("--out", default="")
    parser.add_argument("--resamples", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    with open(args.settings, encoding="utf-8") as handle:
        document = expand(json.load(handle))
    settings, baseline_name = read_settings(document)
    corpora = args.corpora.split(",")
    chosen = set(filter(None, args.persons.split(",")))
    people = [(c, p) for c in corpora for p in finished_persons(c, args.split, args.partial) if not chosen or p in chosen]
    if not people:
        raise SystemExit("no finished person")
    loaded = {key: load_person(key[0], args.split, key[1], args.partial) for key in people}
    units = {f"{c}/{p}": len(loaded[(c, p)][0]) for c, p in people}
    print(f"persons {len(people)}, units {sum(units.values())}: {units}", flush=True)
    ordered = sorted(settings, key=lambda s: s.name != baseline_name)
    results = {}
    seconds = {}
    for index, setting in enumerate(ordered):
        started = time.perf_counter()
        results[setting.name] = {key: run_person(setting, loaded[key][0], loaded[key][2]) for key in people}
        seconds[setting.name] = time.perf_counter() - started
        print(f"[{index + 1}/{len(ordered)}] {setting.name} {seconds[setting.name]:.1f} s", flush=True)
    base = results[baseline_name]
    groups = {"pooled": people}
    for corpus in corpora:
        keys = [k for k in people if k[0] == corpus]
        if keys:
            groups[corpus] = keys
    report = {"split": args.split, "partial": args.partial, "baseline": baseline_name, "units": units,
              "resamples": args.resamples, "seed": args.seed, "settings": {}}
    for setting in settings:
        per = results[setting.name]
        entry = {}
        for group, keys in groups.items():
            entry[group] = summarize([per[k] for k in keys], [base[k] for k in keys])
        entry["paired"] = {group: paired(per, base, keys, args.resamples, args.seed) for group, keys in groups.items()}
        entry["persons"] = {f"{c}/{p}": summarize([per[(c, p)]], [base[(c, p)]]) for c, p in people}
        entry["setting"] = setting_record(setting)
        entry["seconds"] = seconds[setting.name]
        report["settings"][setting.name] = entry
    name = args.out or pathlib.Path(args.settings).stem
    out_dir = OUT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    lines = [f"# Stage A sweep {name}", "",
             f"Split {args.split}{' (partial persons included)' if args.partial else ''}; "
             f"{len(people)} persons, {sum(units.values())} units; baseline {baseline_name}. "
             "Δ columns are percentage points against the baseline; the interval is a paired bootstrap "
             f"over persons ({args.resamples} resamples); better/worse counts persons.", ""]
    for group in groups:
        lines += table(report, group)
    (out_dir / f"{name}.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(table(report, "pooled")))


if __name__ == "__main__":
    main()
