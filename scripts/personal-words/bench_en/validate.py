"""Stage B of the English benchmark: types one person's stream with the real engine and the
personal table set through personal_engine.py, and compares every word with the stage A replay
of the same setting.

The model numbers come from the person's precompute. A request that the precompute lacks goes to
a live lm_score with --live-threads, or counts as a model miss (the rule then keeps the engine's
choice) when --live-threads is 0.

Usage, in WSL:
    LD_LIBRARY_PATH=<llama lib> python3 validate.py --settings settings/first.jsonl --setting "count g1 k1" \
        --person hn/dev/170d067ce1a1f10e --out <agreement.json> [--live-threads 1]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import sim
from sim import rerank, personal_store
from replay import load_settings, replay_person


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--setting", required=True, help="the name of one line of the settings file")
    parser.add_argument("--person", required=True, help="corpus/split/person")
    parser.add_argument("--precompute", type=Path, default=sim.OUT / "precompute")
    parser.add_argument("--strip", type=Path, default=sim.OUT / "strip", help="repaired strip files of repair_strip.py")
    parser.add_argument("--sentences", type=int)
    parser.add_argument("--live-threads", type=int, default=0)
    parser.add_argument("--lm", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    settings = {s["name"]: s for s in load_settings(arguments.settings)}
    setting = settings[arguments.setting]
    corpus, split, person = arguments.person.split("/")
    # The repaired strip of repair_strip.py, as sweep.py and replay.py read it.
    data = sim.load_person(arguments.precompute / corpus / split / f"{person}.json", arguments.strip, corpus, split)
    stream = sim.load_stream(sim.STREAMS / corpus / split / f"{person}.jsonl")[:arguments.sentences]
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)

    started = time.monotonic()
    replayed, replay_counters = replay_person(data, stream, setting, capitals)
    replay_seconds = time.monotonic() - started

    live = None
    if arguments.live_threads:
        live = rerank.LanguageModel(arguments.lm, arguments.model, arguments.live_threads, no_context=False,
                                    prompt_format=sim.PROMPT_FORMAT)
        sim.drain_stderr(live, arguments.out.with_suffix(".lm_score.err"))
    # A fresh copy of the caches, so the live answers do not change the replay's data.
    model = sim.CachedModel(json.loads(json.dumps(data["lm"])), json.loads(json.dumps(data["stock"])), live)
    engine = sim.LiveEngine(data["lexicon"])
    store = None
    if setting.get("store") is not None:
        store = personal_store.PersonalWords(sim.store_settings(setting["store"]))

    def strip(values, previous_word, prefix, weight):
        return engine.predicted(previous_word, prefix, weight), True

    started = time.monotonic()
    live_results, live_counters = sim.simulate(stream, engine, model, capitals, store,
                                               setting.get("personal_weight", 0.0), strip=strip,
                                               prediction_weight=setting.get("prediction_weight", 1.0))
    live_seconds = time.monotonic() - started
    live_counters["live_model_requests"] = model.live_requests

    if len(live_results) != len(replayed):
        raise SystemExit(f"stage A typed {len(replayed)} words and stage B {len(live_results)}")
    differences = []
    strip_differences = 0
    for a, b in zip(replayed, live_results):
        if a.final != b.final or a.right != b.right:
            differences.append({"sentence": a.sentence, "clean": a.clean, "typed": a.typed,
                                "stage_a": a.final, "stage_b": b.final})
        strip_differences += sum(a.strip.get(k) != b.strip.get(k) for k in set(a.strip) | set(b.strip))
    report = {
        "person": arguments.person, "setting": setting, "words": len(replayed),
        "words_that_differ": len(differences), "right_flags_that_differ": sum(
            a.right != b.right for a, b in zip(replayed, live_results)),
        "strip_entries_that_differ": strip_differences,
        "stage_a": dict(sim.metrics(replayed), **replay_counters), "stage_b": dict(sim.metrics(live_results), **live_counters),
        "seconds": {"stage_a": replay_seconds, "stage_b": live_seconds},
        "differences": differences[:200],
    }
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "differences"}, indent=1))
    for d in differences[:30]:
        print(json.dumps(d))
    if live is not None:
        live.close()


if __name__ == "__main__":
    main()
