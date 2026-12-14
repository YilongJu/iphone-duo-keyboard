"""Stage A replay of the English benchmark: types every person's stream again in pure Python from
the precompute, once per setting of a settings file, and writes the metrics.

Settings file: one JSON object per line.
    {"name": "baseline", "store": null}
    {"name": "mdi g1 mu100", "store": {"mode": "mdi", "gamma": 1, "mu": 100}, "personal_weight": 0,
     "prediction_weight": 1}
"store" holds fields of store.Settings (scripts/personal-words/store/store.py); a field left out
keeps its value there. "personal_weight" is the personalWeight of the re-ranking rule (default 0),
"prediction_weight" the engine's personal_prediction_weight for the strip (default 1). The line
named "baseline" (store null) is required: harm and gain are counted against it.

Usage (WSL or Windows, standard library only):
    python3 replay.py --settings settings/first.jsonl --out <results.json> hn/dev blogs/dev
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import sim
from sim import rerank, personal_store


def load_settings(path: Path) -> list[dict]:
    settings = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    names = [s["name"] for s in settings]
    if len(set(names)) != len(names):
        raise SystemExit("two settings share a name")
    if not any(s["name"] == "baseline" and s.get("store") is None for s in settings):
        raise SystemExit("the settings need a line named baseline with store null")
    for s in settings:
        unknown = set(s) - {"name", "store", "personal_weight", "prediction_weight"}
        if unknown:
            raise SystemExit(f"setting {s['name']}: unknown fields {sorted(unknown)}")
        if s.get("store") is not None:
            settings_object = sim.store_settings(s["store"])
            settings_object.validate()
            if settings_object.mode == personal_store.INTERPOLATE:
                raise SystemExit(f"setting {s['name']}: stage A emulates mode 1 (mdi, count) only")
    settings.sort(key=lambda s: s["name"] != "baseline")
    return settings


def replay_person(data: dict, stream: list[dict], setting: dict, capitals):
    engine = sim.ReplayEngine(data)
    model = sim.CachedModel(data["lm"], data["stock"])
    store = None
    if setting.get("store") is not None:
        store = personal_store.PersonalWords(sim.store_settings(setting["store"]))

    def strip(values, previous_word, prefix, weight):
        return sim.strip_from_cache(data, values, previous_word, prefix, weight)

    results, counters = sim.simulate(stream, engine, model, capitals, store, setting.get("personal_weight", 0.0),
                                     strip=strip, prediction_weight=setting.get("prediction_weight", 1.0))
    counters["cover_misses"] = engine.cover_misses
    return results, counters


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--precompute", type=Path, default=sim.OUT / "precompute")
    parser.add_argument("--strip", type=Path, default=sim.OUT / "strip", help="repaired strip files of repair_strip.py")
    parser.add_argument("--sentences", type=int, help="first sentences per person (must match the precompute)")
    parser.add_argument("--words-out", type=Path, help="folder for the per-word results of every person and setting")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("parts", nargs="+")
    arguments = parser.parse_args()
    settings = load_settings(arguments.settings)
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    report = {"settings": settings, "parts": {}, "timing": {}}
    replay_seconds = replay_words = 0
    all_rows: dict[str, list[dict]] = {s["name"]: [] for s in settings}
    for part in arguments.parts:
        corpus, split = part.split("/")
        folder = arguments.precompute / corpus / split
        files = sorted(p for p in folder.glob("*.json") if not p.name.startswith("state"))
        part_rows: dict[str, list[dict]] = {s["name"]: [] for s in settings}
        persons = {}
        for path in files:
            data = sim.load_person(path, arguments.strip, corpus, split)
            stream = sim.load_stream(sim.STREAMS / corpus / split / f"{path.stem}.jsonl")[:arguments.sentences]
            baseline = None
            person = {}
            for setting in settings:
                started = time.monotonic()
                results, counters = replay_person(data, stream, setting, capitals)
                replay_seconds += time.monotonic() - started
                replay_words += len(results)
                row = sim.metrics(results, baseline)
                row.update(counters)
                if setting["name"] == "baseline":
                    baseline = results
                person[setting["name"]] = row
                part_rows[setting["name"]].append(row)
                all_rows[setting["name"]].append(row)
                if arguments.words_out:
                    arguments.words_out.mkdir(parents=True, exist_ok=True)
                    with (arguments.words_out / f"{corpus}-{split}-{path.stem}-{setting['name'].replace(' ', '_')}.tsv").open(
                            "w", encoding="utf-8") as file:
                        for r in results:
                            file.write(f"{r.sentence}\t{r.clean}\t{r.typed}\t{r.final}\t{int(r.right)}\n")
            persons[path.stem] = person
            print(part, path.stem, " | ".join(
                f"{name}: wer {row['word_error_rate']:.4f} fc {row['false_corrections']} fix {row['slips_fixed']}/{row['slipped']}"
                f" harm {row.get('harm', '-')} gain {row.get('gain', '-')}" for name, row in person.items()), flush=True)
        report["parts"][part] = {"persons": persons,
                                 "pooled": {name: sim.pooled(rows) for name, rows in part_rows.items() if rows}}
    report["pooled"] = {name: sim.pooled(rows) for name, rows in all_rows.items() if rows}
    report["timing"] = {"replay_seconds": replay_seconds, "replayed_words": replay_words,
                        "ms_per_word": 1000 * replay_seconds / max(1, replay_words)}
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    for name, row in report["pooled"].items():
        print("pooled", name, json.dumps({k: (round(v, 5) if isinstance(v, float) else v) for k, v in row.items()}))
    print("timing", json.dumps(report["timing"]))


if __name__ == "__main__":
    main()
