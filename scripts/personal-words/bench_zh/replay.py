"""Stage A replay: re-ranks the precomputed readings with the personal values of each setting and
emulates the keyboard (README.md, "Stage A"). Pure Python, standard library only.

    python3 replay.py SETTINGS.json --corpora zhihu,v2ex --split dev [--persons a,b] [--out NAME]

Uses every person whose precompute is complete (state.json), unless --persons names some.
Writes build/personal-words/bench_zh/results/<NAME>.json and prints the pooled table.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from common import KEYBOARD_PER_END, KEYBOARD_READINGS, OUT, read_units, syllable_ends, walk
from simulate import (HARNESS_FIELDS, OldMemory, Personal, PersonResult, learn_unit, model_choice, personal_part,
                      read_settings, summarize, type_unit)
import store as store_module


def load_person(corpus: str, split: str, person: str, partial: bool = False) -> tuple[list[dict], list[dict], dict]:
    """Precomputed records, the matching stream units, and the word log probabilities."""
    records = []
    word_lp = {}
    with open(OUT / "pre" / corpus / split / f"{person}.jsonl", encoding="utf-8") as handle:
        for line in handle:
            if partial and not line.endswith("\n"):
                break  # the precompute is still writing this line
            record = json.loads(line)
            records.append(record)
            word_lp.update({int(k): v for k, v in record["w"].items()})
    units = list(walk(read_units(corpus, split, person)))
    if partial:
        units = units[:len(records)]
    if len(units) != len(records):
        raise ValueError(f"{corpus}/{split}/{person}: {len(records)} records for {len(units)} units; precompute unfinished")
    for (index, unit, _, previous), record in zip(units, records):
        if record["i"] != index or record["text"] != unit["text"] or record["prev"] != previous:
            raise AssertionError(f"record {record['i']} does not match unit {index}")
        record["syllables"] = unit["syllables"]
    return records, units, word_lp


def unit_words(record: dict) -> list[tuple[int, str]] | None:
    """(word number, store key) of the intended text, from duo_pinyin_segment."""
    if not record["seg"]:
        return None
    ends = syllable_ends(record["syllables"])
    place = {end: k for k, end in enumerate(ends)}
    words = []
    start = 0
    for number, end in record["seg"]:
        if end not in place:
            raise AssertionError(f"segment end {end} is inside a syllable of {record['letters']}")
        words.append((number, store_module.zh_key(record["letters"][ends[start]:end], record["text"][start:place[end]])))
        start = place[end]
    return words


def keyboard_list(step: dict, deep: bool, personal: Personal | None, weight: float, previous: int | None = None):
    """The keyboard's readings for a step: re-ranked by e + p, the top 8 (at most 4 per last word),
    then the model rule. Returns (candidates in keyboard order, first candidate text). previous:
    the word before the step, whose pair with each reading's first word enters p
    (pairs_across_units); the engine scores e stay those read with no previous word."""
    readings = step["r"]
    if not readings:
        return [(c[0], c[1]) for c in step["c"]], None
    if personal is None or not personal.words and not personal.pairs:
        parts = [0.0] * len(readings)
    else:
        parts = [personal_part(r[3], personal, previous) for r in readings]
    eligible = range(len(readings))
    extra = step.get("x")
    if extra is not None and not parts[extra] > 0:
        # The intended reading that the deep list lacks competes only with a personal part above 0.
        eligible = [i for i in eligible if i != extra]
    order = sorted(eligible, key=lambda i: (-(readings[i][1] + parts[i]), i))
    if deep:
        top = []
        per = {}
        for i in order:
            seg = readings[i][3]
            end = seg[-1][0] if seg else ("none", i)
            if per.get(end, 0) >= KEYBOARD_PER_END:
                continue
            per[end] = per.get(end, 0) + 1
            top.append(i)
            if len(top) == KEYBOARD_READINGS:
                break
    else:
        top = order
    scores = [readings[i][1] + parts[i] for i in top]
    lead = model_choice(scores, [readings[i][4] for i in top], [parts[i] for i in top], weight)
    chosen = [top[lead]] + [i for k, i in enumerate(top) if k != lead]
    candidates = [(readings[i][0], readings[i][2]) for i in chosen] + [(c[0], c[1]) for c in step["c"]]
    return candidates, readings[top[lead]][0]


def run_person(setting, records: list[dict], word_lp: dict) -> PersonResult:
    if setting.use_previous:
        raise ValueError("stage A has no readings after a previous word; use stage_b.py for use_previous")
    old = OldMemory() if setting.old_memory else None
    personal = Personal(setting) if setting.store is not None else None
    if personal is not None:
        personal.word_lp = word_lp
    result = PersonResult()
    seen: dict[str, int] = {}
    fixed: set = set()
    last_word: dict[int, int | None] = {}
    for record in records:
        steps = {step["k"]: (j, step) for j, step in enumerate(record["s"])}
        words = unit_words(record)
        previous = last_word.get(record["prev"]) if record["prev"] is not None else None
        before = {}  # character offset -> the intended word that ends there
        if setting.pairs_across_units:
            before[0] = previous
            if words:
                end = 0
                for number, key in words:
                    end += len(key.split(store_module.FIELD_SEPARATOR)[2])
                    before[end] = number

        def step_at(offset, rest_letters, steps=steps, before=before):
            found = steps.get(offset)
            if found is None:
                return None
            j, step = found
            return keyboard_list(step, j == 0, personal, setting.personal_weight, before.get(offset))

        letters = record["letters"]
        unit = type_unit(letters, record["text"], record["syllables"], step_at, old)
        seen[letters] = seen.get(letters, 0) + 1
        result.units.append(unit)
        result.letters.append(letters)
        result.occurrence.append(seen[letters])
        result.fixed_before.append(letters in fixed)
        if not unit.first_right:
            fixed.add(letters)
        last_word[record["i"]] = words[-1][0] if words else None
        if personal is not None and words:
            learn_unit(personal, setting, words, previous, unit, record["text"])
    return result


def finished_persons(corpus: str, split: str, partial: bool) -> list[str]:
    """Persons whose precompute is complete. Each precompute shard writes its own state file; the
    entry with the most units done wins. With partial, also every person whose record file holds
    at least one complete line, because a shard writes its state file only every 200 units."""
    if partial:
        folder = OUT / "pre" / corpus / split
        found = []
        for path in sorted(folder.glob("*.jsonl")):
            with open(path, encoding="utf-8") as handle:
                if handle.readline().endswith("\n"):
                    found.append(path.stem)
        return found
    state: dict = {}
    for path in sorted((OUT / "pre").glob("state*.json")):
        for key, value in json.loads(path.read_text(encoding="utf-8")).items():
            if key not in state or value["done"] > state[key]["done"]:
                state[key] = value
    prefix = f"{corpus}/{split}/"
    return sorted(k[len(prefix):] for k, v in state.items()
                  if k.startswith(prefix) and (v["done"] == v["units"] or partial and v["done"] > 0))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("settings")
    parser.add_argument("--corpora", default="zhihu,v2ex")
    parser.add_argument("--split", default="dev")
    parser.add_argument("--persons", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--partial", action="store_true", help="also use the finished start of unfinished persons")
    args = parser.parse_args()
    with open(args.settings, encoding="utf-8") as handle:
        settings, baseline_name = read_settings(json.load(handle))
    chosen = set(filter(None, args.persons.split(",")))
    people = []
    for corpus in args.corpora.split(","):
        for person in finished_persons(corpus, args.split, args.partial):
            if not chosen or person in chosen:
                people.append((corpus, person))
    if not people:
        raise SystemExit("no finished person")
    loaded = {}
    for corpus, person in people:
        loaded[(corpus, person)] = load_person(corpus, args.split, person, args.partial)
    results = {}
    timing = {}
    for setting in sorted(settings, key=lambda s: s.name != baseline_name):
        started = time.perf_counter()
        results[setting.name] = {key: run_person(setting, loaded[key][0], loaded[key][2]) for key in people}
        timing[setting.name] = time.perf_counter() - started
    total_units = sum(len(loaded[key][0]) for key in people)
    report = {"split": args.split, "partial": args.partial, "persons": [f"{c}/{p}" for c, p in people], "baseline": baseline_name,
              "settings": {}, "seconds_per_unit": {}}
    base = results[baseline_name]
    for setting in settings:
        per = results[setting.name]
        entry = {"pooled": summarize(list(per.values()), list(base.values()))}
        for corpus in args.corpora.split(","):
            keys = [k for k in people if k[0] == corpus]
            if keys:
                entry[corpus] = summarize([per[k] for k in keys], [base[k] for k in keys])
        entry["persons"] = {f"{c}/{p}": summarize([per[(c, p)]], [base[(c, p)]]) for c, p in people}
        entry["setting"] = setting_record(setting)
        report["settings"][setting.name] = entry
        report["seconds_per_unit"][setting.name] = timing[setting.name] / total_units
    name = args.out or pathlib_stem(args.settings)
    out_dir = OUT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"persons {len(people)}, units {total_units}")
    header = f"{'setting':34} {'first':>7} {'picks':>6} {'chars':>7} {'fail':>6} {'repeat':>7} {'N=1':>6} {'N=2':>6} {'N=3':>6} {'N=4+':>6} {'r->w':>6} {'w->r':>6} {'ms/u':>6}"
    print(header)
    for setting in settings:
        p = report["settings"][setting.name]["pooled"]
        n = p["by_occurrence"]
        fmt = lambda x: "  -   " if x is None else f"{x:.4f}"
        print(f"{setting.name:34} {p['first_accuracy']:7.4f} {p['picks_per_unit']:6.3f} {p['char_accuracy']:7.4f} "
              f"{p['failures']:6.4f} {fmt(p['repeat_error_rate']):>7} {fmt(n['1']['first_accuracy'])} "
              f"{fmt(n['2']['first_accuracy'])} {fmt(n['3']['first_accuracy'])} {fmt(n['4+']['first_accuracy'])} "
              f"{p['right_to_wrong']:6.4f} {p['wrong_to_right']:6.4f} {report['seconds_per_unit'][setting.name] * 1000:6.2f}")


def setting_record(setting) -> dict:
    """Every field of a setting, for the result file."""
    record = {key: getattr(setting, key) for key in HARNESS_FIELDS}
    record["store"] = None if setting.store is None else dict(setting.store.__dict__)
    return record


def pathlib_stem(path: str) -> str:
    import pathlib
    return pathlib.Path(path).stem


if __name__ == "__main__":
    main()
